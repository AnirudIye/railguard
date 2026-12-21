"""The retrain worker against a Postgres testcontainer; trainers are stubs except the slow test.
Synthetic data."""

import json
import threading
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import insert, select
from sqlalchemy.orm import Session, sessionmaker

from rg_common.inventory import (
    AuditLog,
    Finding,
    FindingSource,
    Model,
    ModelVersion,
    RetrainRequest,
    RetrainStatus,
    Severity,
    Status,
    decision_log,
    ensure_partition,
    label_log,
    make_engine,
)
from rg_common.settings import Settings
from rg_train.dataset import build_dataset
from rg_train.worker import claim, poll_once, run_and_submit

RUN = Path("unused")
AT = datetime(2027, 1, 4, tzinfo=UTC)
pytestmark = pytest.mark.usefixtures("no_dotenv")  # poll_once builds Settings()


@pytest.fixture
def factory(db_url: str):  # type: ignore[no-untyped-def]
    engine = make_engine(db_url)
    yield sessionmaker(engine)
    engine.dispose()


def queue(session: Session, model: Model, *, requested: int = 90, breach: int = 90) -> int:
    finding = Finding(
        model_id=model.id, source=FindingSource.MONITORING, severity=Severity.HIGH,
        title="t", detail="d", metric="score_psi", first_sim_day=breach, last_sim_day=breach,
    )  # fmt: skip
    session.add(finding)
    session.flush()
    req = RetrainRequest(
        model_id=model.id, reason_finding_id=finding.id, status=RetrainStatus.QUEUED,
        requested_sim_day=requested, breach_sim_day=breach,
    )  # fmt: skip
    session.add(req)
    session.commit()
    return req.id


def labels(session: Session, n: int, *, pay_day: int, label_day: int, tag: str = "a") -> None:
    ensure_partition(session.connection(), pay_day)
    ids = [f"{tag}{pay_day}-{i}" for i in range(n)]
    session.execute(insert(decision_log), [
        {"sim_day": pay_day, "uetr": u, "event_time": AT, "decision": "ALLOW", "mode": "MODEL",
         "rules_fired": [], "features": [0.0], "amount_cents": 1, "kafka_partition": 0,
         "kafka_offset": i + (0 if tag == "a" else 10_000)}
        for i, u in enumerate(ids)
    ])  # fmt: skip
    session.execute(insert(label_log), [
        {"uetr": u, "is_fraud": True, "labelled_at": AT, "label_sim_day": label_day,
         "source": "test"}
        for u in ids
    ])  # fmt: skip
    session.commit()


def stub(version_id: int | None = None, calls: list[dict[str, Any]] | None = None) -> Any:
    def trainer(run_dir: Path, **kw: Any) -> int:
        if calls is not None:
            calls.append(kw)
        if version_id is None:
            raise RuntimeError("x" * 600)
        return version_id

    return trainer


def poll(factory: Any, day: int, trainer: Any = None) -> str:
    return poll_once(factory, run_dir=RUN, current_sim_day=day, artifacts=Path("a"),
                     trainer=trainer or stub(1))  # fmt: skip


def test_skip_locked_one_claimant(factory: Any, registered: Model, session: Session) -> None:
    queue(session, registered)
    got: list[RetrainRequest | None] = []
    held, done = threading.Event(), threading.Event()

    def first() -> None:
        with factory() as s:
            got.append(claim(s))  # keeps its row lock until `done`
            held.set()
            done.wait(10)

    t = threading.Thread(target=first)
    t.start()
    assert held.wait(10)
    with factory() as s:
        second = claim(s)
    done.set()
    t.join()
    assert second is None and got[0] is not None


def test_waits_then_releases_on_labels(factory: Any, registered: Model, session: Session) -> None:
    queue(session, registered)
    labels(session, 49, pay_day=91, label_day=95)
    assert poll(factory, 96) == "waiting"
    assert session.scalars(select(RetrainRequest)).one().status is RetrainStatus.WAITING_FOR_LABELS
    labels(session, 1, pay_day=92, label_day=96, tag="b")
    assert poll(factory, 96) == "released:labels"
    session.expire_all()
    req = session.scalars(select(RetrainRequest)).one()
    assert (req.released_sim_day, req.release_reason) == (96, "labels")
    release = session.scalars(select(AuditLog).where(AuditLog.action == "retrain.release")).one()
    assert release.payload["count"] == 50 and release.payload["sim_day"] == 96


def test_labels_before_breach_day_dont_count(  # R9
    factory: Any, registered: Model, session: Session
) -> None:
    queue(session, registered, breach=90)
    labels(session, 60, pay_day=89, label_day=95)  # created before the breach
    labels(session, 60, pay_day=90, label_day=95, tag="b")  # on the breach day: not after it
    labels(session, 60, pay_day=95, label_day=99, tag="c")  # labelled after the current day
    assert poll(factory, 96) == "waiting"


def test_releases_on_max_wait(factory: Any, registered: Model, session: Session) -> None:
    queue(session, registered, requested=90)
    assert poll(factory, 99) == "waiting"
    assert poll(factory, 100) == "released:max_wait"


def test_retry_with_backoff_then_failed(factory: Any, registered: Model, session: Session) -> None:
    queue(session, registered)
    assert poll(factory, 100) == "released:max_wait"
    for attempt in (1, 2):
        assert poll(factory, 100, stub()) == "failed"
        session.expire_all()
        req = session.scalars(select(RetrainRequest)).one()
        assert req.status is RetrainStatus.WAITING_FOR_LABELS and req.attempts == attempt
        assert req.last_error is not None and len(req.last_error) == 500
        assert req.next_attempt_at is not None
        wait = (req.next_attempt_at - datetime.now(UTC)).total_seconds()
        assert 5 * 2**attempt - 5 < wait <= 5 * 2**attempt
        assert poll(factory, 100, stub(1)) == "idle"  # still backing off
        req.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    assert poll(factory, 100, stub()) == "failed"
    session.expire_all()
    assert session.scalars(select(RetrainRequest)).one().status is RetrainStatus.FAILED
    assert session.scalars(select(AuditLog).where(AuditLog.action == "retrain.failed")).one()
    trail = session.scalars(
        select(AuditLog).where(AuditLog.action.like("retrain.%")).order_by(AuditLog.id)
    ).all()
    assert [a.action for a in trail] == [
        "retrain.waiting", "retrain.release", "retrain.running", "retrain.retry",
        "retrain.running", "retrain.retry", "retrain.running", "retrain.failed",
    ]  # fmt: skip
    running, retry = trail[2], trail[3]
    assert running.payload["attempt"] == 1 and running.payload["sim_day"] == 100
    assert retry.payload["attempts"] == 1 and retry.payload["reason"] == "error"
    assert retry.payload["next_attempt_at"] and len(retry.payload["error"]) == 500
    assert poll(factory, 100) == "idle"


def test_done_links_version_and_finding(factory: Any, registered: Model, session: Session) -> None:
    rid = queue(session, registered)
    mv = ModelVersion(
        model_id=registered.id, version=2, status=Status.SUBMITTED, artifact_uri="s3://x",
        artifact_sha256="2" * 64, meta={}, feature_spec_version="1", developer="anirud.dev",
        git_commit="abc", dataset_sha256="3" * 64,
    )  # fmt: skip
    session.add(mv)
    session.commit()
    calls: list[dict[str, Any]] = []
    assert poll(factory, 100) == "released:max_wait"
    assert poll(factory, 100, stub(mv.id, calls)) == "done:v2"
    session.expire_all()
    req = session.get(RetrainRequest, rid)
    assert req is not None and req.status is RetrainStatus.DONE
    assert req.result_version_id == mv.id
    assert calls[0]["retrain"] == {"request_id": rid, "finding_id": req.reason_finding_id}
    assert calls[0]["as_of_day"] == 100 and calls[0]["recent_positives"] is True
    assert calls[0]["recent_negatives"] is False  # ADR-014: v2 ages, so A3 needs no negatives
    assert calls[0]["feature_spec"] == "v2"
    assert calls[0]["recency_weight_days"] == 14 and calls[0]["developer"] == "anirud.dev"
    done = session.scalars(select(AuditLog).where(AuditLog.action == "retrain.done")).one()
    assert done.payload["version_id"] == mv.id


def test_worker_trains_real_challenger_on_small_run(
    factory: Any, registered: Model, session: Session, settings: Settings, s3: Any,
    small_run: Path, tmp_path: Path,
) -> None:  # fmt: skip
    queue(session, registered, requested=60, breach=50)
    trainer = partial(run_and_submit, settings=settings, client=s3, trials=2, seed=5)

    def go() -> str:
        return poll_once(factory, run_dir=small_run, current_sim_day=70, artifacts=tmp_path,
                         trainer=trainer)  # fmt: skip

    assert go() == "released:max_wait"
    assert go() == "done:v1"
    session.expire_all()
    req = session.scalars(select(RetrainRequest)).one()
    mv = session.get(ModelVersion, req.result_version_id)
    assert mv is not None and mv.status is Status.SUBMITTED
    assert mv.meta["training_rule"]["recent_positives"] is True
    assert mv.meta["training_rule"]["recent_negatives"] is False
    assert mv.meta["retrain"] == {"request_id": req.id, "finding_id": req.reason_finding_id}
    # What rg-wb validate recomputes: the dataset rebuilt under the recorded training rule.
    assert mv.meta["feature_spec_version"] == "v2"  # ADR-014
    rebuilt = build_dataset(
        small_run,
        mv.meta["label_as_of_day"],
        feature_spec=mv.meta["feature_spec_version"],
        **mv.meta["training_rule"],
    )
    assert rebuilt.sha256 == mv.dataset_sha256
    assert json.loads((tmp_path / "v1" / "model_meta.json").read_text())["version"] == 1


def plant_running(session: Session, rid: int, *, lease_in: float) -> None:
    req = session.get(RetrainRequest, rid)
    assert req is not None
    req.status, req.released_sim_day, req.release_reason = RetrainStatus.RUNNING, 100, "max_wait"
    req.next_attempt_at = datetime.now(UTC) + timedelta(seconds=lease_in)
    session.commit()


def test_expired_running_lease_is_reclaimed(
    factory: Any, registered: Model, session: Session
) -> None:
    rid = queue(session, registered)
    plant_running(session, rid, lease_in=-60)  # the worker died mid-training
    assert poll(factory, 100) == "failed"
    session.expire_all()
    req = session.get(RetrainRequest, rid)
    assert req is not None and req.attempts == 1
    assert req.last_error == "lease expired: worker stopped during training"
    retry = session.scalars(select(AuditLog).where(AuditLog.action == "retrain.retry")).one()
    assert retry.payload["reason"] == "lease_expired"
    assert req.status is RetrainStatus.WAITING_FOR_LABELS and req.released_sim_day == 100
    assert req.next_attempt_at is not None and req.next_attempt_at > datetime.now(UTC)
    req.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()
    mv = ModelVersion(
        model_id=registered.id, version=2, status=Status.SUBMITTED, artifact_uri="s3://x",
        artifact_sha256="2" * 64, meta={}, feature_spec_version="1", developer="anirud.dev",
        git_commit="abc", dataset_sha256="3" * 64,
    )  # fmt: skip
    session.add(mv)
    session.commit()
    assert poll(factory, 100, stub(mv.id)) == "done:v2"  # retrains on the next poll


def test_live_running_lease_not_reclaimed(
    factory: Any, registered: Model, session: Session
) -> None:
    rid = queue(session, registered)
    plant_running(session, rid, lease_in=3600)
    assert poll(factory, 100) == "idle"
    session.expire_all()
    req = session.get(RetrainRequest, rid)
    assert req is not None and req.status is RetrainStatus.RUNNING and req.attempts == 0


def test_running_sets_a_database_clock_lease(
    factory: Any, registered: Model, session: Session
) -> None:
    rid = queue(session, registered)
    assert poll(factory, 100) == "released:max_wait"
    seen: list[datetime | None] = []

    def trainer(run_dir: Path, **kw: Any) -> int:
        session.expire_all()
        req = session.get(RetrainRequest, rid)
        assert req is not None and req.status is RetrainStatus.RUNNING
        seen.append(req.next_attempt_at)
        raise RuntimeError("stop")

    assert poll_once(factory, run_dir=RUN, current_sim_day=100, artifacts=Path("a"),
                     trainer=trainer, lease_s=600) == "failed"  # fmt: skip
    lease = seen[0]
    assert lease is not None
    assert 500 < (lease - datetime.now(UTC)).total_seconds() <= 601
