"""Workbench actions. They add and flush but never commit; the caller owns the transaction."""

import json
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rg_common.inventory import (
    Approval,
    ApprovalDecision,
    Deployment,
    DeploymentMode,
    Finding,
    FindingSource,
    FindingStatus,
    Level,
    LifecycleAction,
    Model,
    ModelVersion,
    MonitoringRun,
    Severity,
    ShadowComparison,
    Status,
    ValidationRun,
    add_unique,
    audit,
    lifecycle_event,
    transition,
)
from rg_common.objectstore import get_verified, parse_s3_uri, put_bytes, s3_uri
from rg_common.settings import Settings
from rg_wb.identity import refuse_developer
from rg_wb.report.render import findings_json, render_html
from rg_wb.tiers import TIER_RULES, tier_for

# Model names become object keys and folders under rg_reports_dir, so nothing that leaves them.
MODEL_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")


class ActionError(Exception):
    pass


def is_batch_only(version: ModelVersion) -> bool:
    """A credit version scores loan files, never the payments stream (ADR-016)."""
    return bool(version.meta.get("domain", "payments") != "payments")


def find_version(
    session: Session, name: str, number: int, *, lock: bool = False
) -> tuple[Model, ModelVersion]:
    """A model and one of its versions. With lock, decisions about one model take turns: the
    model's row stays locked until the caller's transaction ends."""
    if lock:
        # In a statement of its own. A joined SELECT ... FOR UPDATE would wait too, but then return
        # the version as it was before the wait.
        session.execute(select(Model.id).where(Model.name == name).with_for_update(key_share=True))
    found = session.execute(
        select(Model, ModelVersion)
        .join(ModelVersion, ModelVersion.model_id == Model.id)
        .where(Model.name == name, ModelVersion.version == number)
        .execution_options(populate_existing=lock)
    ).one_or_none()
    if found is None:
        raise ActionError(f"{name} has no version {number}")
    return found[0], found[1]


def register_model(
    session: Session, *, actor: str, name: str, purpose: str, materiality: Level, complexity: Level
) -> Model:
    if not MODEL_NAME.fullmatch(name):
        raise ActionError(
            f"model name {name!r} must be a lowercase letter, then up to 62 lowercase letters, "
            "digits or underscores"
        )
    model = Model(
        name=name,
        purpose=purpose,
        owner=actor,
        materiality=materiality,
        complexity=complexity,
        risk_tier=tier_for(materiality, complexity),
    )
    if not add_unique(session, model):
        raise ActionError(f"model {name!r} is already registered")
    audit(
        session,
        actor=actor,
        action="model.register",
        entity="model",
        entity_id=model.id,
        payload={"name": name, "risk_tier": model.risk_tier},
    )
    return model


def open_finding(
    session: Session,
    *,
    actor: str,
    model: Model,
    version: int | None,
    severity: Severity,
    title: str,
    detail: str,
    source: FindingSource = FindingSource.VALIDATION,
) -> Finding:
    finding = Finding(
        model_id=model.id,
        version_id=None if version is None else find_version(session, model.name, version)[1].id,
        source=source,
        severity=severity,
        title=title,
        detail=detail,
    )
    session.add(finding)
    session.flush()
    audit(
        session,
        actor=actor,
        action="finding.open",
        entity="finding",
        entity_id=finding.id,
        payload={"severity": severity.value, "title": title, "version": version},
    )
    return finding


def close_finding(session: Session, *, actor: str, finding_id: int, resolution: str) -> Finding:
    finding = session.get(Finding, finding_id, with_for_update=True)
    if finding is None:
        raise ActionError(f"no finding {finding_id}")
    if not resolution.strip():
        raise ActionError("closing a finding needs a non-empty resolution")
    if finding.status is FindingStatus.CLOSED:
        raise ActionError(f"finding {finding_id} is already closed")
    version = session.get(ModelVersion, finding.version_id) if finding.version_id else None
    model = session.get(Model, finding.model_id)
    assert model is not None  # foreign key
    refuse_developer(actor, version.developer if version else model.owner, "close a finding")
    finding.status = FindingStatus.CLOSED
    finding.closed_at = datetime.now(UTC)
    finding.closed_by = actor
    finding.resolution = resolution
    session.flush()
    audit(
        session,
        actor=actor,
        action="finding.close",
        entity="finding",
        entity_id=finding.id,
        payload={"resolution": resolution},
    )
    return finding


def latest_run(session: Session, version_id: int) -> ValidationRun | None:
    """The version's latest finished run. A crashed run's row has no result and is passed over."""
    return session.scalar(
        select(ValidationRun)
        .where(ValidationRun.version_id == version_id, ValidationRun.result.is_not(None))
        .order_by(ValidationRun.id.desc())
    )


def monitor_sim_day(session: Session) -> int | None:
    """The monitor's latest closed sim day: the newest day it wrote a monitoring run for."""
    return session.scalar(select(func.max(MonitoringRun.sim_day)))


def due_for_revalidation(session: Session, as_of_day: int) -> list[tuple[Model, ModelVersion, int]]:
    """Approved or deployed versions whose latest approval's revalidation day is on or before
    as_of_day (spec 10.2, 10.5), as (model, version, due day), most overdue first. A credit
    version's day counts from 1999, not from the simulation's start, so it's left out."""
    latest = (
        select(func.max(Approval.id))
        .where(Approval.decision == ApprovalDecision.APPROVE)
        .group_by(Approval.version_id)
    )
    rows = session.execute(
        select(Model, ModelVersion, Approval.revalidate_by_sim_day)
        .join(ModelVersion, ModelVersion.model_id == Model.id)
        .join(Approval, Approval.version_id == ModelVersion.id)
        .where(
            Approval.id.in_(latest),
            ModelVersion.status.in_((Status.APPROVED, Status.DEPLOYED)),
            Approval.revalidate_by_sim_day <= as_of_day,
        )
        .order_by(Approval.revalidate_by_sim_day, Model.name, ModelVersion.version)
    ).all()
    return [
        (m, v, day)
        for m, v, day in rows
        if day is not None and not is_batch_only(v)  # the WHERE already drops NULLs
    ]


def approve(
    session: Session, client: Any, settings: Settings, *, name: str, version: int, actor: str,
    conditions: str,
) -> Approval:  # fmt: skip
    return _decide(session, client, settings, ApprovalDecision.APPROVE, name, version, actor,
                   conditions)  # fmt: skip


def reject(
    session: Session, client: Any, settings: Settings, *, name: str, version: int, actor: str,
    reason: str,
) -> Approval:  # fmt: skip
    if not reason.strip():
        raise ActionError("rejecting a version needs a non-empty reason")
    return _decide(session, client, settings, ApprovalDecision.REJECT, name, version, actor, reason)


def _decide(
    session: Session, client: Any, settings: Settings, decision: ApprovalDecision, name: str,
    number: int, actor: str, conditions: str,
) -> Approval:  # fmt: skip
    """The second-line decision (spec 4.3), in one transaction the caller commits. The signed
    report is uploaded before that commit, so a failure after the upload leaves only an unreferenced
    file. It shows the version's findings as they are at the decision, not as validate saw them. A
    version rejected while IN_VALIDATION has no finished run, so there is no report to sign."""
    model, mv = find_version(session, name, number, lock=True)
    verb = decision.value.lower()
    refuse_developer(actor, mv.developer, verb, what="approval")
    allowed = (Status.VALIDATED_PASS,) if decision is ApprovalDecision.APPROVE else (
        Status.VALIDATED_PASS, Status.VALIDATED_FAIL, Status.IN_VALIDATION)  # fmt: skip
    if mv.status not in allowed:
        live = mv.status in (Status.APPROVED, Status.DEPLOYED)
        hint = " (retire it instead)" if live and decision is ApprovalDecision.REJECT else ""
        raise ActionError(
            f"cannot {verb} {name} v{number}: status is {mv.status.value}, not "
            f"{' or '.join(s.value for s in allowed)}{hint}"
        )
    if decision is ApprovalDecision.APPROVE:
        high = session.scalars(
            select(Finding.id).where(
                Finding.version_id == mv.id,
                Finding.severity == Severity.HIGH,
                Finding.status == FindingStatus.OPEN,
            ).order_by(Finding.id)
        ).all()  # fmt: skip
        if high:
            raise ActionError(
                f"cannot approve {name} v{number}: open HIGH findings "
                + ", ".join(f"#{i}" for i in high)
                + "; close them first"
            )
    run, context = None, {}
    if mv.status is not Status.IN_VALIDATION:
        run = latest_run(session, mv.id)
        if run is None or not run.summary or not run.report_uri or not run.report_sha256:
            raise ActionError(f"{name} v{number} has no finished validation run with a report")
        bucket, key = parse_s3_uri(run.report_uri)
        context = json.loads(get_verified(client, bucket, f"{key.rsplit('/', 1)[0]}/context.json",
                                          run.summary["context_sha256"]))  # fmt: skip
    decided_at = datetime.now(UTC)
    days = TIER_RULES[model.risk_tier].revalidate_days
    approval = Approval(
        version_id=mv.id,
        approver=actor,
        decision=decision,
        conditions=conditions,
        decided_at=decided_at,
        revalidate_by_sim_day=mv.meta["label_as_of_day"] + days
        if decision is ApprovalDecision.APPROVE
        else None,
    )  # fmt: skip
    session.add(approval)
    transition(
        session, mv, Status.APPROVED if decision is ApprovalDecision.APPROVE else Status.REJECTED,
        actor=actor, payload={"run_id": run and run.id},
    )  # fmt: skip
    hashes = {}
    if run is not None:
        context["findings"] = findings_json(session.scalars(
            select(Finding).where(Finding.version_id == mv.id).order_by(Finding.id)))  # fmt: skip
        html = render_html(context, {"decision": decision.value, "approver": actor,
                                     "decided_at": f"{decided_at:%F %T} UTC",
                                     "conditions": conditions}).encode()  # fmt: skip
        folder = f"{model.name}/{mv.version}/run-{run.id}"
        signed = put_bytes(client, bucket, f"reports/{folder}/report-signed.html", html)
        local = settings.rg_reports_dir / folder / "report-signed.html"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(html)
        hashes = {"old_report_sha256": run.report_sha256, "new_report_sha256": signed}
        run.report_uri = s3_uri(bucket, f"reports/{folder}/report-signed.html")
        run.report_sha256 = signed
    session.flush()
    audit(
        session, actor=actor, action=f"approval.{decision.value}", entity="model_version",
        entity_id=mv.id,
        payload={"approval_id": approval.id, "conditions": conditions, "run_id": run and run.id,
                 "revalidate_by_sim_day": approval.revalidate_by_sim_day, **hashes},
    )  # fmt: skip
    return approval


def current_deployment(session: Session, model: Model, mode: DeploymentMode) -> Deployment | None:
    return session.scalar(
        select(Deployment).where(
            Deployment.model_id == model.id,
            Deployment.mode == mode,
            Deployment.ended_at.is_(None),
        )
    )


def _start(session: Session, mv: ModelVersion, mode: DeploymentMode, actor: str) -> Deployment:
    dep = Deployment(model_id=mv.model_id, version_id=mv.id, mode=mode, promoted_by=actor)
    session.add(dep)
    session.flush()
    audit(session, actor=actor, action="deployment.start", entity="deployment", entity_id=dep.id,
          payload={"version_id": mv.id, "mode": mode.value})  # fmt: skip
    return dep


def _end(session: Session, dep: Deployment, actor: str) -> None:
    dep.ended_at = datetime.now(UTC)
    session.flush()
    audit(session, actor=actor, action="deployment.end", entity="deployment", entity_id=dep.id,
          payload={"version_id": dep.version_id, "mode": dep.mode.value})  # fmt: skip


def promote(
    session: Session, *, name: str, version: int, actor: str, mode: DeploymentMode
) -> Deployment:
    """Promotion under spec 4.3 step 4 and plan D5-D7; one transaction the caller commits."""
    model, mv = find_version(session, name, version, lock=True)
    refuse_developer(actor, mv.developer, "promote", what="promotion")
    label = f"{name} v{version}"
    if is_batch_only(mv):
        raise ActionError(f"{label} is a batch model; it is never deployed")
    shadow = current_deployment(session, model, DeploymentMode.SHADOW)
    is_shadow = shadow is not None and shadow.version_id == mv.id
    first = False
    need = TIER_RULES[model.risk_tier].shadow_days
    if mode is DeploymentMode.SHADOW:
        if mv.status is not Status.APPROVED:
            raise ActionError(
                f"cannot promote {label} to shadow: status is {mv.status.value}, not APPROVED"
            )
        if shadow is not None:
            other = session.get_one(ModelVersion, shadow.version_id).version
            raise ActionError(
                f"cannot promote {label} to shadow: {name} v{other} is already the shadow; "
                "retire it first"
            )
    elif is_shadow:
        if mv.status is not Status.DEPLOYED:  # defensive: a bypassed write could leave this
            raise ActionError(
                f"cannot promote {label} to champion: it is the shadow but its status is "
                f"{mv.status.value}, not DEPLOYED"
            )
    else:
        if mv.status is not Status.APPROVED:
            raise ActionError(
                f"cannot promote {label} to champion: it is not the current shadow "
                f"(status is {mv.status.value})"
            )
        if shadow is not None:
            other = session.get_one(ModelVersion, shadow.version_id).version
            raise ActionError(
                f"cannot promote {label} to champion: {name} v{other} is the shadow; "
                "promote it or retire it first"
            )
        had_champion = session.scalar(
            select(Deployment.id)
            .where(Deployment.model_id == model.id, Deployment.mode == DeploymentMode.CHAMPION)
            .limit(1)
        )
        if had_champion and need > 0:
            raise ActionError(
                f"cannot promote {label} to champion: {name} has had a champion, so there is "
                "no second exemption; shadow it first"
            )
        first = need > 0
    high = session.scalars(
        select(Finding.id).where(
            Finding.version_id == mv.id,
            Finding.severity == Severity.HIGH,
            Finding.status == FindingStatus.OPEN,
        ).order_by(Finding.id)
    ).all()  # fmt: skip
    if high:
        raise ActionError(
            f"cannot promote {label}: open HIGH findings "
            + ", ".join(f"#{i}" for i in high)
            + "; close them first"
        )
    old = current_deployment(session, model, DeploymentMode.CHAMPION)
    if mode is DeploymentMode.CHAMPION and not first and need > 0:
        # With no champion, a comparison with the scorer's rules-only decisions (NULL) counts.
        against = ShadowComparison.champion_version_id.is_(None) if old is None else (
            ShadowComparison.champion_version_id == old.version_id)  # fmt: skip
        cmp = session.scalar(
            select(ShadowComparison)
            .where(ShadowComparison.version_id == mv.id, against)
            .order_by(ShadowComparison.id.desc())
        )
        if cmp is None:
            raise ActionError(
                f"cannot promote {label} to champion: it has no shadow comparison against "
                + ("the current champion" if old else "the scorer's rules-only decisions")
            )
        if cmp.sim_days < need:
            raise ActionError(
                f"cannot promote {label} to champion: its latest comparison covers "
                f"{cmp.sim_days} of {need} sim-days"
            )

    def event(v: ModelVersion, action: LifecycleAction) -> None:
        lifecycle_event(session, version=v, action=action, actor=actor)

    if mode is DeploymentMode.SHADOW:
        transition(session, mv, Status.DEPLOYED, actor=actor, payload={"mode": "SHADOW"})
        dep = _start(session, mv, mode, actor)
        event(mv, LifecycleAction.PROMOTED_SHADOW)
        return dep
    if not is_shadow:
        transition(session, mv, Status.DEPLOYED, actor=actor, payload={"mode": "CHAMPION"})
    if first:
        audit(session, actor=actor, action="promotion.first_model_exemption",
              entity="model_version", entity_id=mv.id, payload={"model": name})  # fmt: skip
    if need == 0:
        audit(session, actor=actor, action="promotion.no_shadow_required",
              entity="model_version", entity_id=mv.id,
              payload={"tier": model.risk_tier})  # fmt: skip
    if is_shadow:
        assert shadow is not None
        _end(session, shadow, actor)
        event(mv, LifecycleAction.SHADOW_ENDED)
    if old is not None:  # first: a model never has two open champions (uq_deployments_one_open)
        _end(session, old, actor)
    dep = _start(session, mv, mode, actor)
    event(mv, LifecycleAction.PROMOTED_CHAMPION)
    if old is not None:
        old_mv = session.get_one(ModelVersion, old.version_id)
        transition(session, old_mv, Status.RETIRED, actor=actor, payload={"replaced_by": version})
        event(old_mv, LifecycleAction.RETIRED)
        # spec 11.4 step 4 (PROGRESS Open 16): the replaced champion's monitoring findings close
        resolution = f"replaced by v{version} (deployment {dep.id})"
        for f in session.scalars(
            select(Finding).where(
                Finding.version_id == old_mv.id,
                Finding.source == FindingSource.MONITORING,
                Finding.status == FindingStatus.OPEN,
            ).order_by(Finding.id)
        ).all():  # fmt: skip
            f.status, f.closed_at, f.closed_by = FindingStatus.CLOSED, datetime.now(UTC), actor
            f.resolution, f.closed_by_deployment_id = resolution, dep.id
            audit(session, actor=actor, action="finding.close", entity="finding", entity_id=f.id,
                  payload={"resolution": resolution, "deployment_id": dep.id})  # fmt: skip
        session.flush()
    return dep


def retire(session: Session, *, name: str, version: int, actor: str) -> ModelVersion:
    """Retire an approved or deployed version, ending its open deployments. Retiring the champion
    with no successor leaves the scorer rules-only (ADR-012)."""
    _, mv = find_version(session, name, version, lock=True)
    refuse_developer(actor, mv.developer, "retire", what="retirement")
    if mv.status not in (Status.APPROVED, Status.DEPLOYED):
        raise ActionError(
            f"cannot retire {name} v{version}: status is {mv.status.value}, "
            "not APPROVED or DEPLOYED"
        )
    for dep in session.scalars(
        select(Deployment).where(Deployment.version_id == mv.id, Deployment.ended_at.is_(None))
    ).all():
        _end(session, dep, actor)
    transition(session, mv, Status.RETIRED, actor=actor)
    if not is_batch_only(mv):  # the scorer never knew about a batch model
        lifecycle_event(session, version=mv, action=LifecycleAction.RETIRED, actor=actor)
    return mv
