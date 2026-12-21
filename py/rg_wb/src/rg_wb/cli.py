"""rg-wb: the model-risk workbench. Payments data is synthetic; loan data is Freddie Mac's."""

import json
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

import typer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rg_common.inventory import (
    Approval,
    AuditLog,
    Deployment,
    DeploymentMode,
    Finding,
    FindingStatus,
    Level,
    Model,
    ModelVersion,
    Severity,
    ShadowComparison,
    TestResult,
    make_engine,
)
from rg_common.objectstore import IntegrityError, get_verified, parse_s3_uri, s3_client
from rg_common.settings import Settings
from rg_credit.dataset import date_of
from rg_credit.run import BANNER as CREDIT_BANNER
from rg_train.evaluate import BANNER
from rg_wb import actions
from rg_wb import db as wb_db
from rg_wb.identity import IdentityError, resolve
from rg_wb.scorer_jar import ScorerJarError
from rg_wb.shadow import compare_shadow
from rg_wb.validate import validate

HELP = (
    "Railguard model-risk workbench. The payments data is synthetic. "
    "The loan data is Freddie Mac's, for non-commercial research."
)
app = typer.Typer(help=HELP)
db_app = typer.Typer(help="Inventory database.")
model_app = typer.Typer(help="Registered models.")
version_app = typer.Typer(help="Model versions.")
finding_app = typer.Typer(help="Validation and monitoring findings.")
report_app = typer.Typer(help="Validation reports.")
audit_app = typer.Typer(help="The audit log.")
app.add_typer(db_app, name="db")
app.add_typer(model_app, name="model")
app.add_typer(version_app, name="version")
app.add_typer(finding_app, name="finding")
app.add_typer(report_app, name="report")
app.add_typer(audit_app, name="audit")


@app.callback(help=HELP)
def _wb(
    ctx: typer.Context,
    as_: Annotated[
        str | None, typer.Option("--as", help="Acting identity, else RG_IDENTITY.")
    ] = None,
) -> None:
    ctx.obj = as_


@contextmanager
def _work(ctx: typer.Context, *, write: bool = False) -> Iterator[tuple[Session, str]]:
    """A session (committed on success) and the acting identity; refusals exit 1 on stderr."""
    settings = Settings()  # type: ignore[call-arg]
    engine = make_engine(settings.database_url)
    try:
        with Session(engine) as session:
            actor = resolve(ctx.obj, settings) if write else ""
            yield session, actor
            session.commit()
    except (actions.ActionError, IdentityError, IntegrityError, ScorerJarError) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e
    finally:
        engine.dispose()


def _model(session: Session, name: str) -> Model:
    model = session.scalar(select(Model).where(Model.name == name))
    if model is None:
        raise actions.ActionError(f"no model named {name!r}")
    return model


def _version(session: Session, name: str, number: int) -> ModelVersion:
    model = _model(session, name)
    mv = session.scalar(
        select(ModelVersion).where(
            ModelVersion.model_id == model.id, ModelVersion.version == number
        )
    )
    if mv is None:
        raise actions.ActionError(f"{name} has no version {number}")
    return mv


def _batch_only(session: Session, name: str, number: int) -> bool:
    """Whether it's a credit version; False for one that doesn't exist, which the action refuses."""
    mv = session.scalar(
        select(ModelVersion)
        .join(Model, Model.id == ModelVersion.model_id)
        .where(Model.name == name, ModelVersion.version == number)
    )
    return mv is not None and actions.is_batch_only(mv)


@db_app.command("upgrade")
def upgrade_cmd() -> None:
    """Migrate the inventory database to the latest revision."""
    wb_db.upgrade(Settings().database_url)  # type: ignore[call-arg]


@model_app.command("register")
def model_register(
    ctx: typer.Context,
    name: Annotated[str, typer.Option()],
    purpose: Annotated[str, typer.Option()],
    materiality: Annotated[Level, typer.Option(case_sensitive=False)],
    complexity: Annotated[Level, typer.Option(case_sensitive=False)],
) -> None:
    """Register a model; its risk tier follows from materiality and complexity."""
    with _work(ctx, write=True) as (session, actor):
        m = actions.register_model(
            session,
            actor=actor,
            name=name,
            purpose=purpose,
            materiality=materiality,
            complexity=complexity,
        )
        typer.echo(f"registered {m.name}: Tier {m.risk_tier}")


@model_app.command("list")
def model_list(ctx: typer.Context) -> None:
    """List the registered models: tier, materiality, complexity and number of versions."""
    with _work(ctx) as (session, _):
        rows = session.execute(
            select(Model, func.count(ModelVersion.id))
            .outerjoin(ModelVersion, ModelVersion.model_id == Model.id)
            .group_by(Model.id)
            .order_by(Model.name)
        )
        for m, n in rows:
            typer.echo(
                f"{m.name}  Tier {m.risk_tier}  materiality {m.materiality.value}  "
                f"complexity {m.complexity.value}  {n} version{'' if n == 1 else 's'}"
            )


@version_app.command("list")
def version_list(ctx: typer.Context, name: str) -> None:
    """List a model's versions."""
    with _work(ctx) as (session, _):
        model = _model(session, name)
        for v in session.scalars(
            select(ModelVersion)
            .where(ModelVersion.model_id == model.id)
            .order_by(ModelVersion.version)
        ):
            typer.echo(
                f"{name} v{v.version}  {v.status.value}  {v.developer}  {v.created_at:%F %R}"
            )


@version_app.command("show")
def version_show(ctx: typer.Context, name: str, version: int) -> None:
    """Show one version: status, hashes, latest run, open findings and approval."""
    with _work(ctx) as (session, _):
        v = _version(session, name, version)
        typer.echo(f"{name} v{v.version}  {v.status.value}")
        typer.echo(f"developer:  {v.developer}")
        typer.echo(f"artifact:   {v.artifact_sha256}")
        typer.echo(f"dataset:    {v.dataset_sha256}")
        typer.echo(f"git commit: {v.git_commit}")
        run = actions.latest_run(session, v.id)
        typer.echo(f"latest run: {run.result.value if run and run.result else 'none'}")
        counts = session.execute(
            select(Finding.severity, func.count())
            .where(Finding.version_id == v.id, Finding.status == FindingStatus.OPEN)
            .group_by(Finding.severity)
        ).all()
        by_sev = {sev: n for sev, n in counts}
        typer.echo(
            "open findings: "
            + (", ".join(f"{s.value} {by_sev[s]}" for s in Severity if s in by_sev) or "none")
        )
        approval = session.scalar(
            select(Approval).where(Approval.version_id == v.id).order_by(Approval.id.desc())
        )
        if approval:
            typer.echo(f"approval:   {approval.decision.value} by {approval.approver}")
        dep = session.scalar(
            select(Deployment).where(Deployment.version_id == v.id, Deployment.ended_at.is_(None))
        )
        if dep:
            typer.echo(f"deployment: {dep.mode.value} since {dep.started_at:%F %T}")
        cmp = session.scalar(
            select(ShadowComparison)
            .where(ShadowComparison.version_id == v.id)
            .order_by(ShadowComparison.id.desc())
        )
        if cmp:
            champ = cmp.champion_version_id and session.get(ModelVersion, cmp.champion_version_id)
            vs = f"champion v{champ.version}" if champ else "the scorer's rules only"
            typer.echo(f"shadow comparison: {cmp.sim_days} sim-days vs {vs}")


@app.command("validate")
def validate_cmd(ctx: typer.Context, name: str, version: int) -> None:
    """Run the validation suite on a submitted version and write its report."""
    settings = Settings()  # type: ignore[call-arg]
    with _work(ctx, write=True) as (session, actor):
        typer.echo(CREDIT_BANNER if _batch_only(session, name, version) else BANNER)
        run = validate(
            session, s3_client(settings), settings, name=name, version=version, actor=actor
        )
        for r in session.scalars(
            select(TestResult).where(TestResult.run_id == run.id).order_by(TestResult.id)
        ):
            value = "" if r.value is None else f"{r.value:.4g}"
            typer.echo(f"{r.test_id:<9} {r.status.value:<4}  {value:<10}  {r.threshold or ''}")
        assert run.result is not None  # validate always sets it
        typer.echo(f"result: {run.result.value}")
        typer.echo(f"report: {run.report_uri} (sha256 {run.report_sha256})")


@app.command("approve")
def approve_cmd(
    ctx: typer.Context, name: str, version: int, conditions: Annotated[str, typer.Option()]
) -> None:
    """Approve a validated version, not as its developer; signs the report."""
    settings = Settings()  # type: ignore[call-arg]
    with _work(ctx, write=True) as (session, actor):
        a = actions.approve(session, s3_client(settings), settings, name=name, version=version,
                            actor=actor, conditions=conditions)  # fmt: skip
        day = a.revalidate_by_sim_day
        assert day is not None  # approve always sets it
        due = date_of(day) if _batch_only(session, name, version) else f"sim-day {day}"
        typer.echo(f"approved {name} v{version}; revalidate by {due}")


@app.command("reject")
def reject_cmd(
    ctx: typer.Context, name: str, version: int, reason: Annotated[str, typer.Option()]
) -> None:
    """Reject a validated version, not as its developer; signs the report."""
    settings = Settings()  # type: ignore[call-arg]
    with _work(ctx, write=True) as (session, actor):
        actions.reject(session, s3_client(settings), settings, name=name, version=version,
                       actor=actor, reason=reason)  # fmt: skip
        typer.echo(f"rejected {name} v{version}")


@app.command("promote")
def promote_cmd(
    ctx: typer.Context, name: str, version: int,
    mode: Annotated[DeploymentMode, typer.Option(case_sensitive=False)],
) -> None:  # fmt: skip
    """Promote an approved version to shadow, or a shadowed one to champion."""
    with _work(ctx, write=True) as (session, actor):
        actions.promote(session, name=name, version=version, actor=actor, mode=mode)
        typer.echo(f"promoted {name} v{version} to {mode.value.lower()}")


@app.command("compare-shadow")
def compare_shadow_cmd(ctx: typer.Context, name: str, challenger: int) -> None:
    """Compare the shadow with the champion from the monitor's logs; stores the report and row."""
    settings = Settings()  # type: ignore[call-arg]
    with _work(ctx, write=True) as (session, actor):
        row = compare_shadow(
            session, s3_client(settings), settings,
            name=name, version=challenger, actor=actor,
        )  # fmt: skip
        typer.echo(json.dumps(row.metrics, indent=2))
        typer.echo(f"report: {row.report_uri}")


@app.command("retire")
def retire_cmd(ctx: typer.Context, name: str, version: int) -> None:
    """Retire an approved or deployed version, not as its developer."""
    with _work(ctx, write=True) as (session, actor):
        actions.retire(session, name=name, version=version, actor=actor)
        typer.echo(f"retired {name} v{version}")


@app.command("due")
def due_cmd(
    ctx: typer.Context,
    as_of_day: Annotated[
        int | None, typer.Option(help="Sim day to check against, else the monitor's latest.")
    ] = None,
) -> None:
    """List approved or deployed versions whose revalidation is due or overdue."""
    with _work(ctx) as (session, _):
        if as_of_day is None:
            as_of_day = actions.monitor_sim_day(session)
            if as_of_day is None:
                raise actions.ActionError("the monitor has no sim day yet; pass --as-of-day N")
            typer.echo(f"as of sim-day {as_of_day} (the monitor's latest closed day)")
        else:
            typer.echo(f"as of sim-day {as_of_day}")
        rows = actions.due_for_revalidation(session, as_of_day)
        for m, v, day in rows:
            typer.echo(
                f"{m.name} v{v.version}  {v.status.value}  Tier {m.risk_tier}  "
                f"due sim-day {day}  {as_of_day - day} days overdue"
            )
        if not rows:
            typer.echo("nothing due")


@report_app.command("open")
def report_open(ctx: typer.Context, name: str, version: int) -> None:
    """Download the latest validation report, check its sha256 and open it in a browser."""
    settings = Settings()  # type: ignore[call-arg]
    with _work(ctx) as (session, _):
        v = _version(session, name, version)
        run = actions.latest_run(session, v.id)
        if run is None or run.report_uri is None or run.report_sha256 is None:
            raise actions.ActionError(f"{name} v{version} has no validation report")
        bucket, key = parse_s3_uri(run.report_uri)
        html = get_verified(s3_client(settings), bucket, key, run.report_sha256)
        path = (settings.rg_reports_dir / key.removeprefix("reports/")).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(html)
        webbrowser.open(path.as_uri())
        typer.echo(f"opened {path}")


@finding_app.command("list")
def finding_list(
    ctx: typer.Context,
    model: Annotated[str | None, typer.Option()] = None,
    version: Annotated[int | None, typer.Option()] = None,
    status: Annotated[FindingStatus | None, typer.Option(case_sensitive=False)] = None,
) -> None:
    """List findings, optionally filtered."""
    with _work(ctx) as (session, _):
        q = select(Finding).order_by(Finding.id)
        if model:
            q = q.where(Finding.model_id == _model(session, model).id)
        if version is not None:
            if not model:
                raise actions.ActionError("--version needs --model")
            q = q.where(Finding.version_id == _version(session, model, version).id)
        if status:
            q = q.where(Finding.status == status)
        for f in session.scalars(q):
            typer.echo(f"{f.id}  {f.status.value}  {f.severity.value}  {f.title}")


@finding_app.command("open")
def finding_open(
    ctx: typer.Context,
    model: Annotated[str, typer.Option()],
    version: Annotated[int, typer.Option()],
    severity: Annotated[Severity, typer.Option(case_sensitive=False)],
    title: Annotated[str, typer.Option()],
    detail: Annotated[str, typer.Option()],
) -> None:
    """Open a finding against a model version."""
    with _work(ctx, write=True) as (session, actor):
        f = actions.open_finding(
            session,
            actor=actor,
            model=_model(session, model),
            version=version,
            severity=severity,
            title=title,
            detail=detail,
        )
        typer.echo(f"opened finding {f.id}")


@finding_app.command("close")
def finding_close(
    ctx: typer.Context, finding_id: int, resolution: Annotated[str, typer.Option()]
) -> None:
    """Close a finding with a resolution; not by the version's developer."""
    with _work(ctx, write=True) as (session, actor):
        actions.close_finding(session, actor=actor, finding_id=finding_id, resolution=resolution)
        typer.echo(f"closed finding {finding_id}")


@audit_app.command("tail")
def audit_tail(ctx: typer.Context, n: Annotated[int, typer.Option("-n", min=1)] = 20) -> None:
    """Show the last N audit entries, oldest first."""
    with _work(ctx) as (session, _):
        rows = session.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(n)).all()
        for r in reversed(rows):
            typer.echo(
                f"{r.at:%F %T}  {r.actor}  {r.action}  {r.entity} {r.entity_id}  {r.payload}"
            )
