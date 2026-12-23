"""The daily job against a Postgres testcontainer: logs seeded directly, synthetic data."""

import math
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import numpy as np
import pytest
from confluent_kafka import OFFSET_INVALID, KafkaError, KafkaException, TopicPartition
from prometheus_client import REGISTRY
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from rg_common.drift import bin_edges, shares
from rg_common.inventory import (
    AuditLog,
    DeploymentMode,
    Finding,
    Model,
    ModelVersion,
    MonitoringRun,
    RetrainRequest,
    RetrainStatus,
    Severity,
    Status,
    decision_log,
    ensure_partition,
    make_engine,
    shadow_log,
)
from rg_monitor import service
from rg_monitor.cli import app
from rg_monitor.daily import close_day

NAMES = ["a", "b"]
VAL = np.random.default_rng(0).uniform(0.0, 0.5, size=1000)  # reference scores and features
EDGES = bin_edges(VAL, 10)
BINNED = {"edges": EDGES.tolist(), "expected": shares(VAL, EDGES).tolist()}
META = {
    "t_hold": 0.5,
    "feature_names": NAMES,
    "maturity_days": 30,
    "monitoring_reference": {
        "bins": 10,
        "floor": 1e-4,
        "score": BINNED,
        "features": dict.fromkeys(NAMES, BINNED),
        "test_recall_at_t_hold": 0.8,
    },
}
DRIFTED = np.full(1000, 0.99)


def add_version(session: Session, model: Model, number: int) -> ModelVersion:
    mv = ModelVersion(
        model_id=model.id,
        version=number,
        status=Status.DEPLOYED,
        artifact_uri=f"s3://railguard/models/fraud_gbm/{number}/model.onnx",
        artifact_sha256=f"{number}" * 64,
        meta=META,
        feature_spec_version="1",
        developer="anirud.dev",
        git_commit="abc1234",
        dataset_sha256="1" * 64,
    )
    session.add(mv)
    session.commit()
    return mv


def seed(
    session: Session, day: int, version: int, scores: Any = VAL, *, shadow: bool = False
) -> None:
    """One row per score; 5 in 1000 held, so the hold rate is in band."""
    ensure_partition(session.connection(), day)
    at = datetime(2027, 1, 4, tzinfo=UTC)
    rows = [
        {"sim_day": day, "uetr": f"d{day}-{i}", "event_time": at, "model_name": "fraud_gbm",
         "model_version": version, "score": float(s), "kafka_partition": 0, "kafka_offset": i}
        for i, s in enumerate(scores)
    ]  # fmt: skip
    decide = ["HOLD" if i % 200 == 0 else "ALLOW" for i in range(len(rows))]
    if shadow:
        session.execute(
            insert(shadow_log),
            [
                r | {"would_decide": d, "champion_decision": "ALLOW"}
                for r, d in zip(rows, decide, strict=True)
            ],
        )
    else:
        session.execute(
            insert(decision_log),
            [
                r | {"decision": d, "mode": "MODEL", "rules_fired": [], "amount_cents": 100,
                     "features": [float(VAL[i]), float(VAL[i])]}
                for i, (r, d) in enumerate(zip(rows, decide, strict=True))
            ],
        )  # fmt: skip
    session.commit()


def count(session: Session, entity: Any) -> int:
    return session.scalar(select(func.count()).select_from(entity)) or 0


def actions(session: Session) -> list[str]:
    return list(session.scalars(select(AuditLog.action).order_by(AuditLog.id)))


@pytest.fixture
def v1(session: Session, registered: Model) -> ModelVersion:
    return add_version(session, registered, 1)


def test_close_day_before_live_start_does_nothing(session: Session, v1: ModelVersion) -> None:
    seed(session, 84, 1, DRIFTED)
    assert close_day(session, 84) == []
    assert count(session, MonitoringRun) == 0
    assert count(session, Finding) == 0


def test_high_breach_opens_finding_and_request(session: Session, v1: ModelVersion) -> None:
    seed(session, 85, 1, DRIFTED)
    (run,) = close_day(session, 85)
    session.commit()
    assert run.mode.value == "CHAMPION" and run.version_id == v1.id
    assert run.metrics["partial"] is False and run.metrics["volume"] == 1000
    assert [b["metric"] for b in run.breaches] == ["score_psi"]
    (finding,) = session.scalars(select(Finding))
    assert finding.severity is Severity.HIGH
    assert finding.title == "score_psi breach on fraud_gbm v1"
    assert (finding.metric, finding.feature, finding.first_sim_day) == ("score_psi", None, 85)
    assert finding.evidence[0]["sim_day"] == 85 and finding.evidence[0]["threshold"] == "> 0.25"
    (request,) = session.scalars(select(RetrainRequest))
    assert request.status is RetrainStatus.QUEUED
    assert (request.requested_sim_day, request.breach_sim_day) == (85, 85)
    assert request.reason_finding_id == finding.id
    assert actions(session) == ["finding.open", "retrain.request"]


def test_second_day_appends_evidence_not_new_finding(session: Session, v1: ModelVersion) -> None:
    seed(session, 85, 1, DRIFTED)
    seed(session, 86, 1, DRIFTED)
    close_day(session, 85)
    close_day(session, 86)
    session.commit()
    (finding,) = session.scalars(select(Finding))
    assert [e["sim_day"] for e in finding.evidence] == [85, 86]
    assert (finding.first_sim_day, finding.last_sim_day) == (85, 86)
    assert count(session, RetrainRequest) == 1
    assert actions(session) == ["finding.open", "retrain.request", "finding.evidence"]


def test_close_day_is_idempotent(session: Session, v1: ModelVersion) -> None:
    """Review Focus 4."""
    seed(session, 85, 1, DRIFTED)
    first = [r.id for r in close_day(session, 85)]
    session.commit()
    again = [r.id for r in close_day(session, 85)]
    session.commit()
    assert again == first
    assert count(session, MonitoringRun) == 1
    assert len(session.scalars(select(Finding)).one().evidence) == 1
    assert count(session, RetrainRequest) == 1
    assert count(session, AuditLog) == 2


def test_swap_day_metrics_per_version(
    session: Session, registered: Model, v1: ModelVersion
) -> None:
    """Review Focus 5: a mid-day swap splits the day; each version's metrics are its own."""
    v2 = add_version(session, registered, 2)
    seed(session, 85, 1, VAL[:500])
    ensure_partition(session.connection(), 85)
    session.execute(
        insert(decision_log),
        [
            {"sim_day": 85, "uetr": f"late-{i}", "event_time": datetime(2027, 1, 4, tzinfo=UTC),
             "decision": "ALLOW", "score": 0.99, "model_name": "fraud_gbm", "model_version": 2,
             "mode": "MODEL", "rules_fired": [], "features": [0.1, 0.1], "amount_cents": 1,
             "kafka_partition": 1, "kafka_offset": i}
            for i in range(500)
        ],
    )  # fmt: skip
    session.commit()
    runs = {r.version_id: r for r in close_day(session, 85)}
    assert set(runs) == {v1.id, v2.id}
    assert runs[v1.id].metrics["volume"] == 500 and runs[v2.id].metrics["volume"] == 500
    assert runs[v1.id].metrics["score_psi"] < 0.1 < runs[v2.id].metrics["score_psi"]
    assert all(r.metrics["partial"] for r in runs.values())
    assert runs[v2.id].breaches  # recorded ...
    assert count(session, Finding) == 0  # ... but a partial run opens nothing
    assert count(session, RetrainRequest) == 0


def test_shadow_breach_opens_no_finding(
    session: Session, registered: Model, v1: ModelVersion
) -> None:
    v2 = add_version(session, registered, 2)
    seed(session, 85, 1)
    seed(session, 85, 2, DRIFTED, shadow=True)
    runs = {(r.version_id, r.mode.value): r for r in close_day(session, 85)}
    assert set(runs) == {(v1.id, "CHAMPION"), (v2.id, "SHADOW")}
    assert runs[(v1.id, "CHAMPION")].breaches == []
    assert [b["metric"] for b in runs[(v2.id, "SHADOW")].breaches] == ["score_psi"]
    assert runs[(v2.id, "SHADOW")].metrics["csi"] == pytest.approx({"a": 0.0, "b": 0.0})
    assert count(session, Finding) == 0
    assert count(session, RetrainRequest) == 0


def test_empty_day_opens_nothing(session: Session, v1: ModelVersion) -> None:
    """Review Focus 1 end to end: no labels in the window gives null early recall, no finding."""
    seed(session, 85, 1)
    (run,) = close_day(session, 85)
    assert run.metrics["early_recall"] is None
    assert "early_recall" in run.metrics["na"]
    assert run.breaches == []
    assert close_day(session, 86) == []  # no decisions at all
    assert count(session, Finding) == 0


def test_active_request_not_duplicated(
    session: Session, registered: Model, v1: ModelVersion
) -> None:
    """R7: a HIGH finding while a request is active links to it."""
    active = RetrainRequest(
        model_id=registered.id,
        status=RetrainStatus.RUNNING,
        requested_sim_day=80,
        breach_sim_day=79,
    )
    session.add(active)
    session.commit()
    seed(session, 85, 1, DRIFTED)
    close_day(session, 85)
    session.commit()
    assert count(session, Finding) == 1
    assert count(session, RetrainRequest) == 1
    opened = session.scalars(select(AuditLog).where(AuditLog.action == "finding.open")).one()
    assert opened.payload["retrain_request_id"] == active.id
    assert "retrain.request" not in actions(session)


def test_serve_hook_calls_close_day(monkeypatch: pytest.MonkeyPatch) -> None:
    """T6b: serve's default hook opens a session per day, calls close_day and commits."""
    calls: list[tuple[int, int]] = []

    def fake(session: Session, sim_day: int, *, live_start_day: int) -> list[Any]:
        assert isinstance(session, Session)
        calls.append((sim_day, live_start_day))
        return []

    monkeypatch.setattr(service, "close_day", fake)
    engine = make_engine("postgresql+psycopg://nobody@127.0.0.1:1/none")  # never connects
    service.close_with(engine, live_start_day=90)(91)
    assert calls == [(91, 90)]


def test_close_day_cli_prints_a_line_per_run(
    session: Session, v1: ModelVersion, db_url: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(session, 85, 1, DRIFTED)
    monkeypatch.chdir(tmp_path)  # no developer .env
    env = {"RG_DATABASE_URL": db_url, "POSTGRES_USER": "t", "POSTGRES_PASSWORD": "t",
           "POSTGRES_DB": "t", "S3_ACCESS_KEY": "t", "S3_SECRET_KEY": "t"}  # fmt: skip
    result = CliRunner().invoke(app, ["close-day", "85"], env=env)
    assert result.exit_code == 0, result.output
    assert result.output.startswith("sim day 85 v1 CHAMPION: volume 1000, score PSI ")
    assert result.output.rstrip().endswith("1 breach(es)")


def test_refresh_gauges_exports_hold_recall_and_test_recall(
    session: Session, v1: ModelVersion
) -> None:
    metrics = {"score_psi": 0.3, "csi": {"a": 0.4}, "hold_rate": 0.005, "early_recall": None,
               "early_recall_labels": 0}  # fmt: skip
    session.add(MonitoringRun(version_id=v1.id, sim_day=86, mode=DeploymentMode.CHAMPION,
                              metrics=metrics, breaches=[]))  # fmt: skip
    session.commit()
    service.refresh_gauges(session.get_bind())  # type: ignore[arg-type]

    def gauge(metric: str, feature: str = "") -> float | None:
        return REGISTRY.get_sample_value(
            "railguard_monitor_drift",
            {"model_version": "1", "mode": "CHAMPION", "metric": metric, "feature": feature},
        )

    assert gauge("hold_rate") == 0.005
    assert gauge("early_recall_labels") == 0
    assert gauge("test_recall") == 0.8
    assert gauge("score_psi") == 0.3
    assert gauge("csi", "a") == 0.4
    assert gauge("early_recall") is None  # NA stays absent, never 0


def test_serve_outlives_a_broker_error_in_the_lag_gauge(monkeypatch: pytest.MonkeyPatch) -> None:
    def lag() -> float:
        value = REGISTRY.get_sample_value("railguard_monitor_lag_records")
        assert value is not None
        return value

    def one_turn(*args: object) -> list[object]:
        assert math.isnan(lag())  # unknown until the first refresh, where a new gauge says 0
        service.LAG.set(7)  # from before the broker went away
        consumer.consume.side_effect = KeyboardInterrupt  # stops the loop at its next turn
        return []

    consumer = MagicMock()
    consumer.consume.side_effect = one_turn
    consumer.committed.return_value = [TopicPartition("payments.decisions.v1", 0)]
    consumer.position.return_value = [TopicPartition("payments.decisions.v1", 0)]
    consumer.get_watermark_offsets.side_effect = KafkaException(
        KafkaError(KafkaError.NOT_LEADER_FOR_PARTITION)
    )
    monkeypatch.setattr(service, "Consumer", lambda conf: consumer)
    refresh = MagicMock(return_value=set())
    monkeypatch.setattr(service, "refresh_gauges", refresh)
    for name in ("start_http_server", "make_engine", "wait_for_schema", "seed_partition_max"):
        monkeypatch.setattr(service, name, MagicMock())
    service.LAG.set(0)  # what a new gauge says
    with pytest.raises(KeyboardInterrupt):
        service.serve(MagicMock(run_start_ms=0), close_hook=lambda day: None)
    assert math.isnan(lag())  # unknown, so the panel doesn't show the old 7
    refresh.assert_called_once()  # the gauges from Postgres don't wait for Kafka
    consumer.assignment.return_value = []  # after 45 s the client gives its partitions up
    assert math.isnan(service._lag(consumer))


def test_the_lag_counts_from_the_last_offset_read() -> None:
    def at(*offsets: int) -> list[TopicPartition]:
        return [TopicPartition("payments.decisions.v1", p, o) for p, o in enumerate(offsets)]

    consumer = MagicMock()
    # restarted at 90 with nothing new; read on to 97, past an aborted transaction, with no record
    # to commit; nothing committed yet; stopped at 2 before retention deleted 2 to 4; and at 300
    # before Kafka was emptied
    consumer.committed.return_value = at(90, 90, OFFSET_INVALID, 2, 300)
    consumer.position.return_value = at(OFFSET_INVALID, 97, OFFSET_INVALID, OFFSET_INVALID, 300)
    consumer.get_watermark_offsets.return_value = (5, 100)
    assert service._lag(consumer) == 10 + 3 + 95 + 95 + 0
    # without a limit, the loop would hang for as long as Kafka is away
    for call in (*consumer.committed.mock_calls, *consumer.get_watermark_offsets.mock_calls):
        assert call.kwargs["timeout"] > 0
