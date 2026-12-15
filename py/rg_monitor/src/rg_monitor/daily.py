"""The daily job (§11.2): one monitoring run per version and mode for a closed sim day, findings
de-duplicated per (model, version, metric, feature), and a retrain request per HIGH finding.

Idempotent: a version and mode that already has a run for the day is returned untouched, so its
findings, evidence and requests are never written twice (Review Focus 4).
"""

import logging
from typing import Any

import polars as pl
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from rg_common.inventory import (
    DeploymentMode,
    Finding,
    FindingSource,
    FindingStatus,
    Model,
    ModelVersion,
    MonitoringRun,
    RetrainRequest,
    RetrainStatus,
    Severity,
    audit,
)
from rg_monitor.breaches import Breach, breaches
from rg_monitor.metrics import day_metrics, early_recall_days, labels_known_by, select_window

log = logging.getLogger(__name__)

ACTOR = "rg-monitor"
ACTIVE = (RetrainStatus.QUEUED, RetrainStatus.WAITING_FOR_LABELS, RetrainStatus.RUNNING)
DAY_SCHEMA = {
    "uetr": pl.String,
    "sim_day": pl.Int64,
    "decision": pl.String,
    "score": pl.Float64,
    "features": pl.List(pl.Float64),
}
HISTORY_SCHEMA = {"uetr": pl.String, "sim_day": pl.Int64, "decision": pl.String}
LABEL_SCHEMA = {"uetr": pl.String, "is_fraud": pl.Boolean, "label_sim_day": pl.Int64}

# Per mode: the versions with rows on the day, the day's rows, and the older rows that can count
# toward recall or precision (held, or labelled fraud by day d), which is all _recall reads.
SQL = {
    DeploymentMode.CHAMPION: (
        "SELECT DISTINCT model_name, model_version FROM decision_log "
        "WHERE sim_day = :d AND model_version IS NOT NULL",
        "SELECT uetr, sim_day, decision, score, features FROM decision_log "
        "WHERE sim_day = :d AND model_name = :n AND model_version = :v",
        "SELECT uetr, sim_day, decision FROM decision_log x "
        "WHERE sim_day <= :hi AND model_name = :n AND model_version = :v AND (decision <> 'ALLOW' "
        "OR EXISTS (SELECT 1 FROM label_log l WHERE l.uetr = x.uetr AND l.is_fraud "
        "AND l.label_sim_day <= :d))",
    ),
    DeploymentMode.SHADOW: (
        "SELECT DISTINCT model_name, model_version FROM shadow_log WHERE sim_day = :d",
        # the shadow scores the champion's feature vector, so CSI reads it from decision_log
        "SELECT s.uetr, s.sim_day, s.would_decide, s.score, f.features FROM shadow_log s "
        "JOIN LATERAL (SELECT features FROM decision_log x WHERE x.sim_day = s.sim_day "
        "AND x.uetr = s.uetr LIMIT 1) f ON true "
        "WHERE s.sim_day = :d AND s.model_name = :n AND s.model_version = :v",
        "SELECT uetr, sim_day, would_decide FROM shadow_log x "
        "WHERE sim_day <= :hi AND model_name = :n AND model_version = :v "
        "AND (would_decide <> 'ALLOW' OR EXISTS (SELECT 1 FROM label_log l "
        "WHERE l.uetr = x.uetr AND l.is_fraud AND l.label_sim_day <= :d))",
    ),
}


def _frame(session: Session, sql: str, schema: dict[str, Any], **params: Any) -> pl.DataFrame:
    rows = [tuple(r) for r in session.execute(text(sql), params)]
    return pl.DataFrame(rows, schema=schema, orient="row")


def _version(session: Session, name: str, number: int) -> ModelVersion | None:
    return session.scalar(
        select(ModelVersion)
        .join(Model, Model.id == ModelVersion.model_id)
        .where(Model.name == name, ModelVersion.version == number)
    )


def _run(session: Session, version_id: int, sim_day: int, mode: DeploymentMode) -> Any:
    return session.scalar(
        select(MonitoringRun).where(
            MonitoringRun.version_id == version_id,
            MonitoringRun.sim_day == sim_day,
            MonitoringRun.mode == mode,
        )
    )


def _record(session: Session, mv: ModelVersion, name: str, b: Breach, sim_day: int) -> None:
    """Open the (model, version, metric, feature) finding, or add today's evidence to it."""
    entry = {"sim_day": sim_day, "value": b.value, "threshold": b.threshold}
    finding = session.scalar(
        select(Finding).where(
            Finding.model_id == mv.model_id,
            Finding.version_id == mv.id,
            Finding.source == FindingSource.MONITORING,
            Finding.status == FindingStatus.OPEN,
            Finding.metric == b.metric,
            Finding.feature.is_not_distinct_from(b.feature),
        )
    )
    if finding is not None:  # R6: open until promotion or a human closes it
        finding.evidence = [*finding.evidence, entry]  # a new list, so the JSON change is seen
        finding.last_sim_day = max(
            finding.last_sim_day or sim_day, sim_day
        )  # CLI may run days out of order
        session.flush()
        audit(session, actor=ACTOR, action="finding.evidence", entity="finding",
              entity_id=finding.id, payload=entry)  # fmt: skip
        return

    feature = f" ({b.feature})" if b.feature else ""
    finding = Finding(
        model_id=mv.model_id,
        version_id=mv.id,
        source=FindingSource.MONITORING,
        severity=b.severity,
        title=f"{b.metric} breach on {name} v{mv.version}",
        detail=f"{b.metric}{feature} = {b.value:.4f}, threshold {b.threshold}, on sim day "
        f"{sim_day}. Synthetic data.",
        metric=b.metric,
        feature=b.feature,
        evidence=[entry],
        first_sim_day=sim_day,
        last_sim_day=sim_day,
    )
    session.add(finding)
    session.flush()
    payload: dict[str, Any] = {"severity": b.severity.value, "title": finding.title,
                               "version": mv.version, **entry}  # fmt: skip
    active = None
    if b.severity is Severity.HIGH:
        active = session.scalar(
            select(RetrainRequest.id).where(
                RetrainRequest.model_id == mv.model_id, RetrainRequest.status.in_(ACTIVE)
            )
        )
        if active is not None:  # R7: link to the model's active request, never a second one
            payload["retrain_request_id"] = active
    audit(session, actor=ACTOR, action="finding.open", entity="finding", entity_id=finding.id,
          payload=payload)  # fmt: skip
    if b.severity is Severity.HIGH and active is None:
        request = RetrainRequest(
            model_id=mv.model_id,
            reason_finding_id=finding.id,
            status=RetrainStatus.QUEUED,
            requested_sim_day=sim_day,
            breach_sim_day=sim_day,  # the finding's first_sim_day: it opened today
        )
        session.add(request)
        session.flush()
        audit(session, actor=ACTOR, action="retrain.request", entity="retrain_request",
              entity_id=request.id, payload={"finding_id": finding.id,
                                             "requested_sim_day": sim_day,
                                             "breach_sim_day": sim_day})  # fmt: skip


def close_day(session: Session, sim_day: int, *, live_start_day: int = 85) -> list[MonitoringRun]:
    """Monitor sim day `sim_day` (closed) for every version with rows that day. Flushes; the caller
    commits."""
    if sim_day < live_start_day:
        return []
    d = sim_day
    hi = early_recall_days(d)[1]
    labels = labels_known_by(
        _frame(session, "SELECT uetr, is_fraud, label_sim_day FROM label_log WHERE is_fraud",
               LABEL_SCHEMA),
        d,
    )  # fmt: skip
    dlq = int(session.execute(text("SELECT count(*) FROM dlq_log WHERE sim_day = :d"), {"d": d})
              .scalar_one())  # fmt: skip
    out: list[MonitoringRun] = []
    for mode, (versions_sql, day_sql, history_sql) in SQL.items():
        versions = [(str(n), int(v)) for n, v in session.execute(text(versions_sql), {"d": d})]
        for name, number in sorted(versions):
            mv = _version(session, name, number)
            ref = mv.meta.get("monitoring_reference") if mv else None
            if mv is None or ref is None:
                log.warning("sim day %d: %s v%d has no monitoring reference; skipped", d, name,
                            number)  # fmt: skip
                continue
            if (existing := _run(session, mv.id, d, mode)) is not None:
                out.append(existing)
                continue
            # T6c: a deployment started or ended during the day iff another version of the
            # same model and mode also has rows that day
            partial = sum(n == name for n, _ in versions) > 1
            raw = _frame(session, day_sql, DAY_SCHEMA, d=d, n=name, v=number)
            decisions = raw.unique("uetr", keep="first", maintain_order=True)
            history = _frame(session, history_sql, HISTORY_SCHEMA, d=d, hi=hi, n=name, v=number)
            history = history.unique("uetr", keep="first", maintain_order=True)
            metrics = day_metrics(
                decisions,
                select_window(history, d),
                history.filter(pl.col("sim_day") <= d - mv.meta.get("maturity_days", 30)),
                labels,
                dlq,
                raw.height - decisions.height,
                ref,
                mv.meta["t_hold"],
                mv.meta["feature_names"],
            )
            yesterday = _run(session, mv.id, d - 1, mode)
            found, notes = breaches(metrics, yesterday.metrics if yesterday else None, ref)
            metrics |= {"partial": partial, "notes": notes}
            run = MonitoringRun(
                version_id=mv.id,
                sim_day=d,
                mode=mode,
                metrics=metrics,
                breaches=[
                    {"metric": b.metric, "feature": b.feature, "severity": b.severity.value,
                     "value": b.value, "threshold": b.threshold}
                    for b in found
                ],
            )  # fmt: skip
            session.add(run)
            session.flush()
            out.append(run)
            # Review Focus 5 and shadow: breaches are recorded in the run only
            if mode is DeploymentMode.CHAMPION and not partial:
                for b in found:
                    _record(session, mv, name, b, d)
    session.flush()
    return out
