import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from registry_api.app import create_app
from rg_common.inventory import (
    Finding,
    FindingSource,
    FindingStatus,
    LifecycleEvent,
    Model,
    Severity,
)
from rg_common.settings import Settings


@pytest.fixture
def api(settings: Settings, s3: Any) -> TestClient:
    # moto only intercepts AWS hostnames; the real endpoint is the compose objectstore.
    aws = settings.model_copy(update={"s3_endpoint": "https://s3.amazonaws.com"})
    return TestClient(create_app(aws))


@pytest.fixture
def unmigrated_api(pg_template: str, settings: Settings) -> Iterator[TestClient]:
    name = f"rg_{uuid.uuid4().hex}"
    admin = create_engine(pg_template, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE {name}"))
    url = make_url(pg_template).set(database=name).render_as_string(hide_password=False)
    yield TestClient(create_app(settings.model_copy(update={"rg_database_url": url})))
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()


def add_finding(
    session: Session, model: Model, severity: Severity, status: FindingStatus = FindingStatus.OPEN
) -> None:
    session.add(
        Finding(
            model_id=model.id,
            source=FindingSource.MONITORING,
            severity=severity,
            title="t",
            detail="d",
            status=status,
        )
    )
    session.commit()


def test_metrics_count_open_findings_by_severity(
    api: TestClient,
    session: Session,
    registered: Model,
) -> None:
    add_finding(session, registered, Severity.HIGH)
    add_finding(session, registered, Severity.LOW)
    add_finding(session, registered, Severity.HIGH, status=FindingStatus.CLOSED)
    body = api.get("/metrics").text
    assert 'railguard_open_findings{severity="HIGH"} 1.0' in body
    assert 'railguard_open_findings{severity="LOW"} 1.0' in body
    assert 'railguard_open_findings{severity="MEDIUM"} 0.0' in body
    assert "railguard_inventory_up 1.0" in body


def test_metrics_count_unpublished_outbox_rows(
    api: TestClient,
    session: Session,
) -> None:
    session.add(LifecycleEvent(event={"model_name": "m"}))
    session.add(LifecycleEvent(event={"model_name": "m"}, published_at=datetime.now(UTC)))
    session.commit()
    assert "railguard_lifecycle_outbox_pending 1.0" in api.get("/metrics").text


def test_metrics_answer_while_the_inventory_is_down(
    unmigrated_api: TestClient,
) -> None:
    response = unmigrated_api.get("/metrics")
    assert response.status_code == 200
    assert "railguard_inventory_up 0.0" in response.text
