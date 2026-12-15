from collections.abc import Callable

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rg_common.inventory import (
    DeploymentMode,
    Finding,
    FindingSource,
    FindingStatus,
    ModelVersion,
    MonitoringRun,
    RetrainRequest,
    RetrainStatus,
    Severity,
    Status,
    decision_log,
    ensure_partition,
)
from rg_wb.db import alembic_config


def _finding(v: ModelVersion, status: FindingStatus = FindingStatus.OPEN) -> Finding:
    return Finding(
        model_id=v.model_id,
        version_id=v.id,
        source=FindingSource.MONITORING,
        severity=Severity.HIGH,
        title="t",
        detail="d",
        status=status,
        metric="score_psi",
        feature=None,
    )


def _retrain(v: ModelVersion, status: RetrainStatus) -> RetrainRequest:
    return RetrainRequest(
        model_id=v.model_id, status=status, requested_sim_day=90, breach_sim_day=89
    )


def test_decision_log_partitioned_by_day(session: Session) -> None:
    conn = session.connection()
    ensure_partition(conn, 101)
    ensure_partition(conn, 101)  # idempotent
    ensure_partition(conn, 102)
    for day in (101, 102):
        conn.execute(
            decision_log.insert().values(
                sim_day=day,
                uetr=f"u{day}",
                event_time=text("now()"),
                decision="ALLOW",
                mode="CHAMPION",
                rules_fired=[],
                features=[0.5],
                amount_cents=100,
                kafka_partition=0,
                kafka_offset=day,
            )
        )
    for day in (101, 102):
        n = conn.execute(text(f"select count(*) from decision_log_d{day}")).scalar_one()
        assert n == 1


def test_one_open_monitoring_finding_per_key(
    session: Session, version_in: Callable[[Status], ModelVersion]
) -> None:
    v = version_in(Status.DEPLOYED)
    session.add(_finding(v))
    session.commit()
    session.add(_finding(v, FindingStatus.CLOSED))  # closed ones don't count
    session.commit()
    session.add(_finding(v))
    with pytest.raises(IntegrityError):
        session.commit()


def test_one_active_retrain_request(
    session: Session, version_in: Callable[[Status], ModelVersion]
) -> None:
    v = version_in(Status.DEPLOYED)
    session.add(_retrain(v, RetrainStatus.DONE))
    session.add(_retrain(v, RetrainStatus.QUEUED))
    session.commit()
    session.add(_retrain(v, RetrainStatus.WAITING_FOR_LABELS))
    with pytest.raises(IntegrityError):
        session.commit()


def test_monitoring_run_unique_per_day_and_mode(
    session: Session, version_in: Callable[[Status], ModelVersion]
) -> None:
    v = version_in(Status.DEPLOYED)

    def run(mode: DeploymentMode) -> MonitoringRun:
        return MonitoringRun(version_id=v.id, sim_day=90, mode=mode, metrics={}, breaches=[])

    session.add(run(DeploymentMode.CHAMPION))
    session.add(run(DeploymentMode.SHADOW))
    session.commit()
    session.add(run(DeploymentMode.CHAMPION))
    with pytest.raises(IntegrityError):
        session.commit()


def test_downgrade_0003_round_trip(db_url: str) -> None:
    cfg = alembic_config(db_url)
    command.downgrade(cfg, "0002")
    names = set(inspect(create_engine(db_url)).get_table_names())
    assert not {"decision_log", "monitoring_runs", "retrain_requests"} & names
    cols = {c["name"] for c in inspect(create_engine(db_url)).get_columns("findings")}
    assert "metric" not in cols
    command.upgrade(cfg, "head")
    assert "decision_log" in inspect(create_engine(db_url)).get_table_names()
