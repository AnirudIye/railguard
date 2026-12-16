"""The retrain worker (§11.3): claims a request with SKIP LOCKED, waits for fraud labels (R9),
trains a challenger with the labelled recent fraud and submits it. Synthetic data.

A release leaves the request WAITING_FOR_LABELS with released_sim_day set; the next poll marks
it RUNNING, commits, and trains. A failed attempt returns it to the same released state, so a
retry never waits for labels again.
"""

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from rg_common.inventory import (
    ModelVersion,
    RetrainRequest,
    RetrainStatus,
    audit,
    make_engine,
)
from rg_common.objectstore import s3_client
from rg_common.settings import Settings
from rg_train.run import run
from rg_train.submit import submit

ACTOR = "rg-train-worker"
MIN_LABELS = 50
MAX_WAIT_DAYS = 10
MAX_ATTEMPTS = 3
RECENCY_DAYS = 14
CLAIMABLE = (RetrainStatus.QUEUED, RetrainStatus.WAITING_FOR_LABELS, RetrainStatus.RUNNING)
LEASE_S = 7200  # a RUNNING request is a lease; a dead worker's expires and counts as a failure
LABELS_SQL = text(
    "SELECT count(DISTINCT l.uetr) FROM label_log l JOIN decision_log d ON d.uetr = l.uetr "
    "WHERE l.is_fraud AND d.sim_day > :breach AND l.label_sim_day <= :day"
)


def claim(session: Session) -> RetrainRequest | None:
    """The oldest claimable request, row-locked until the caller commits. RUNNING rows qualify
    only once their lease (next_attempt_at) has expired."""
    return session.scalars(
        select(RetrainRequest)
        .where(
            RetrainRequest.status.in_(CLAIMABLE),
            (RetrainRequest.next_attempt_at.is_(None))
            | (RetrainRequest.next_attempt_at <= func.now()),
        )
        .order_by(RetrainRequest.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    ).first()


def run_and_submit(
    run_dir: Path,
    *,
    as_of_day: int,
    developer: str,
    artifacts_dir: Path,
    recent_positives: bool,
    recency_weight_days: int,
    recent_negatives: bool = False,
    retrain: dict[str, Any],
    feature_spec: str = "v2",
    seed: int = 20270104,
    trials: int = 30,
    settings: Settings | None = None,
    client: Any = None,
) -> int:
    """rg_train.run.run, then submit; returns the new model_versions.id."""
    settings = settings or Settings()  # type: ignore[call-arg]
    out = run(
        run_dir,
        as_of_day,
        developer=developer,
        seed=seed,
        trials=trials,
        artifacts_dir=artifacts_dir,
        recent_positives=recent_positives,
        recent_negatives=recent_negatives,
        recency_weight_days=recency_weight_days,
        retrain=retrain,
        feature_spec=feature_spec,
    )
    engine = make_engine(settings.database_url)
    try:
        with Session(engine) as session:
            version = submit(
                out, session, client or s3_client(settings), settings.s3_bucket, developer=developer
            )
            session.commit()
            return version.id
    finally:
        engine.dispose()


def _fail(session: Session, req: RetrainRequest, error: str, reason: str = "error") -> None:
    """One failed attempt: back to the released-waiting state with backoff, or FAILED after 3."""
    req.attempts += 1
    req.last_error = error[:500]
    if req.attempts >= MAX_ATTEMPTS:
        req.status = RetrainStatus.FAILED
        audit(
            session,
            actor=ACTOR,
            action="retrain.failed",
            entity="retrain_request",
            entity_id=req.id,
            payload={"attempts": req.attempts, "error": req.last_error},
        )
    else:
        req.status = RetrainStatus.WAITING_FOR_LABELS
        req.next_attempt_at = datetime.now(UTC) + timedelta(seconds=2**req.attempts * 5)
        audit(
            session,
            actor=ACTOR,
            action="retrain.retry",
            entity="retrain_request",
            entity_id=req.id,
            payload={
                "attempts": req.attempts,
                "error": req.last_error,
                "reason": reason,
                "next_attempt_at": req.next_attempt_at.isoformat(),
            },
        )
    session.commit()


def poll_once(
    session_factory: sessionmaker[Session],
    *,
    run_dir: Path,
    current_sim_day: int,
    artifacts: Path,
    trainer: Callable[..., int] = run_and_submit,
    lease_s: int = LEASE_S,
) -> str:
    with session_factory() as session:
        req = claim(session)
        if req is None:
            return "idle"
        rid, day = req.id, current_sim_day
        if req.status is RetrainStatus.RUNNING:  # claim() only returns it once its lease expired
            _fail(session, req, "lease expired: worker stopped during training", "lease_expired")
            return "failed"
        if req.status is RetrainStatus.QUEUED:
            req.status = RetrainStatus.WAITING_FOR_LABELS
            audit(
                session,
                actor=ACTOR,
                action="retrain.waiting",
                entity="retrain_request",
                entity_id=rid,
                payload={"sim_day": day},
            )
        if req.released_sim_day is None:
            count = int(
                session.execute(LABELS_SQL, {"breach": req.breach_sim_day, "day": day}).scalar_one()
            )
            if count >= MIN_LABELS:
                reason = "labels"
            elif day - req.requested_sim_day >= MAX_WAIT_DAYS:
                reason = "max_wait"
            else:
                session.commit()
                return "waiting"
            req.released_sim_day, req.release_reason = day, reason
            audit(
                session,
                actor=ACTOR,
                action="retrain.release",
                entity="retrain_request",
                entity_id=rid,
                payload={"condition": reason, "count": count, "sim_day": day},
            )
            session.commit()
            return f"released:{reason}"
        req.status = RetrainStatus.RUNNING
        req.next_attempt_at = func.now() + timedelta(seconds=lease_s)  # Postgres clock
        finding_id = req.reason_finding_id
        audit(
            session,
            actor=ACTOR,
            action="retrain.running",
            entity="retrain_request",
            entity_id=rid,
            payload={"sim_day": day, "lease_s": lease_s, "attempt": req.attempts + 1},
        )
        session.commit()  # RUNNING is visible, and the claim lock is gone, while it trains
        try:
            version_id = trainer(
                run_dir,
                as_of_day=day,
                developer=Settings().rg_developer_identity,  # type: ignore[call-arg]
                artifacts_dir=artifacts,
                recent_positives=True,
                recent_negatives=False,  # ADR-014: stationary ages, so A3 needs no A8 negatives
                feature_spec="v2",
                recency_weight_days=RECENCY_DAYS,
                retrain={"request_id": rid, "finding_id": finding_id},
            )
        except Exception as exc:
            session.rollback()
            req = session.get(RetrainRequest, rid)
            assert req is not None
            _fail(session, req, str(exc))
            return "failed"
        req = session.get(RetrainRequest, rid)
        assert req is not None
        req.status, req.result_version_id = RetrainStatus.DONE, version_id
        audit(
            session,
            actor=ACTOR,
            action="retrain.done",
            entity="retrain_request",
            entity_id=rid,
            payload={"version_id": version_id, "finding_id": finding_id},
        )
        number = session.get(ModelVersion, version_id)
        session.commit()
        return f"done:v{number.version if number else version_id}"


def work(
    session_factory: sessionmaker[Session],
    *,
    run_dir: Path,
    artifacts: Path,
    once: bool,
    poll_s: float,
    sim_day: int | None,
    lease_s: int = LEASE_S,
) -> None:
    """Poll until stopped (or once). Without sim_day, the latest closed day in monitoring_runs."""
    while True:
        day = sim_day
        if day is None:
            with session_factory() as s:
                day = s.execute(text("SELECT max(sim_day) FROM monitoring_runs")).scalar_one()
        result = (
            "idle"
            if day is None
            else poll_once(
                session_factory,
                run_dir=run_dir,
                current_sim_day=day,
                artifacts=artifacts,
                lease_s=lease_s,
            )
        )
        print(result, flush=True)
        if once:
            return
        if result in ("idle", "waiting"):
            time.sleep(poll_s)
