"""The model inventory (spec 10.3): ORM tables, the audit helper and the engine factory.

Callers own the transaction; `audit` only adds its row to the session.
"""

import enum
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from psycopg.errors import UniqueViolation
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Connection,
    DateTime,
    Engine,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Level(enum.Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Status(enum.Enum):
    SUBMITTED = "SUBMITTED"
    IN_VALIDATION = "IN_VALIDATION"
    VALIDATED_PASS = "VALIDATED_PASS"
    VALIDATED_FAIL = "VALIDATED_FAIL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    DEPLOYED = "DEPLOYED"
    RETIRED = "RETIRED"


class RunResult(enum.Enum):
    PASS = "PASS"
    FAIL = "FAIL"


class TestStatus(enum.Enum):
    __test__ = False  # pytest would otherwise try to collect this as a test class
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    NA = "NA"


class Severity(enum.Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class FindingSource(enum.Enum):
    VALIDATION = "VALIDATION"
    MONITORING = "MONITORING"


class FindingStatus(enum.Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class ApprovalDecision(enum.Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class DeploymentMode(enum.Enum):
    CHAMPION = "CHAMPION"
    SHADOW = "SHADOW"


class RetrainStatus(enum.Enum):
    QUEUED = "QUEUED"
    WAITING_FOR_LABELS = "WAITING_FOR_LABELS"  # 18 chars: its column is wider than _enum's
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"


class LifecycleAction(enum.Enum):
    PROMOTED_SHADOW = "PROMOTED_SHADOW"
    PROMOTED_CHAMPION = "PROMOTED_CHAMPION"
    RETIRED = "RETIRED"
    SHADOW_ENDED = "SHADOW_ENDED"


def _enum(cls: type[enum.Enum]) -> Enum:
    # Stored as text (no PG enum type), so adding a value later is not a type migration.
    return Enum(cls, native_enum=False, length=16)


_JSONB = JSON().with_variant(JSONB(), "postgresql")
_TS = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class Model(Base):
    __tablename__ = "models"
    __table_args__ = (CheckConstraint("risk_tier BETWEEN 1 AND 3", name="ck_models_risk_tier"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    purpose: Mapped[str] = mapped_column(Text)
    owner: Mapped[str] = mapped_column(String)
    materiality: Mapped[Level] = mapped_column(_enum(Level))
    complexity: Mapped[Level] = mapped_column(_enum(Level))
    risk_tier: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class ModelVersion(Base):
    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("model_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"))
    version: Mapped[int]
    status: Mapped[Status] = mapped_column(_enum(Status))
    artifact_uri: Mapped[str] = mapped_column(String)
    artifact_sha256: Mapped[str] = mapped_column(String)
    meta: Mapped[dict[str, Any]] = mapped_column(_JSONB)
    feature_spec_version: Mapped[str] = mapped_column(String)
    developer: Mapped[str] = mapped_column(String)
    git_commit: Mapped[str] = mapped_column(String)
    dataset_sha256: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class ValidationRun(Base):
    __tablename__ = "validation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    validator: Mapped[str] = mapped_column(String)
    suite_version: Mapped[str] = mapped_column(String)
    started_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(_TS)
    result: Mapped[RunResult | None] = mapped_column(_enum(RunResult))
    report_uri: Mapped[str | None] = mapped_column(String)
    report_sha256: Mapped[str | None] = mapped_column(String)
    summary: Mapped[dict[str, Any] | None] = mapped_column(_JSONB)


class TestResult(Base):
    __test__ = False
    __tablename__ = "test_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("validation_runs.id"))
    test_id: Mapped[str] = mapped_column(String)
    status: Mapped[TestStatus] = mapped_column(_enum(TestStatus))
    value: Mapped[float | None] = mapped_column(Float)
    threshold: Mapped[str | None] = mapped_column(Text)  # a rule in words (spec 10.6)
    details: Mapped[dict[str, Any] | None] = mapped_column(_JSONB)


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = (
        Index(
            "uq_findings_open_monitoring",
            "model_id",
            "version_id",
            "metric",
            text("coalesce(feature, '')"),
            unique=True,
            postgresql_where=text("source = 'MONITORING' AND status = 'OPEN'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"))
    version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"))
    source: Mapped[FindingSource] = mapped_column(_enum(FindingSource))
    severity: Mapped[Severity] = mapped_column(_enum(Severity))
    title: Mapped[str] = mapped_column(String)
    detail: Mapped[str] = mapped_column(Text)
    status: Mapped[FindingStatus] = mapped_column(_enum(FindingStatus), default=FindingStatus.OPEN)
    opened_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(_TS)
    closed_by: Mapped[str | None] = mapped_column(String)
    resolution: Mapped[str | None] = mapped_column(Text)
    # Monitoring findings (migration 0003). One OPEN per (model, version, metric, feature).
    metric: Mapped[str | None] = mapped_column(Text)
    feature: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list[Any]] = mapped_column(_JSONB, default=list, server_default=text("'[]'"))
    first_sim_day: Mapped[int | None]
    last_sim_day: Mapped[int | None]
    closed_by_deployment_id: Mapped[int | None] = mapped_column(ForeignKey("deployments.id"))


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    approver: Mapped[str] = mapped_column(String)
    decision: Mapped[ApprovalDecision] = mapped_column(_enum(ApprovalDecision))
    conditions: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    revalidate_by_sim_day: Mapped[int | None]


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    actor: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    entity: Mapped[str] = mapped_column(String)
    entity_id: Mapped[int]
    payload: Mapped[dict[str, Any]] = mapped_column(_JSONB)


class Deployment(Base):
    __tablename__ = "deployments"
    __table_args__ = (
        Index(
            "uq_deployments_one_open",
            "model_id",
            "mode",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"))  # the version's, for the index
    version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    mode: Mapped[DeploymentMode] = mapped_column(_enum(DeploymentMode))
    started_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(_TS)
    promoted_by: Mapped[str] = mapped_column(String)


class LifecycleEvent(Base):
    """The outbox: registry-api publishes unpublished rows in id order, then sets published_at."""

    __tablename__ = "lifecycle_events"
    # The message key. A row without one could never be sent, and would block every later row.
    __table_args__ = (
        CheckConstraint(
            "event ->> 'model_name' IS NOT NULL", name="ck_lifecycle_events_model_name"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event: Mapped[dict[str, Any]] = mapped_column(_JSONB)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(_TS)


class ShadowComparison(Base):
    __tablename__ = "shadow_comparisons"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    # NULL: compared with the scorer's rules-only decisions, when the model has no champion
    champion_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"))
    sim_days: Mapped[int]
    metrics: Mapped[dict[str, Any]] = mapped_column(_JSONB)
    report_uri: Mapped[str] = mapped_column(String)
    report_sha256: Mapped[str] = mapped_column(String)
    created_by: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class MonitoringRun(Base):
    __tablename__ = "monitoring_runs"
    __table_args__ = (UniqueConstraint("version_id", "sim_day", "mode"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    sim_day: Mapped[int]
    mode: Mapped[DeploymentMode] = mapped_column(_enum(DeploymentMode))
    metrics: Mapped[dict[str, Any]] = mapped_column(_JSONB)
    breaches: Mapped[list[Any]] = mapped_column(_JSONB)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())


class RetrainRequest(Base):
    __tablename__ = "retrain_requests"
    __table_args__ = (
        Index(
            "uq_retrain_one_active",
            "model_id",
            unique=True,
            postgresql_where=text("status IN ('QUEUED', 'WAITING_FOR_LABELS', 'RUNNING')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"))
    reason_finding_id: Mapped[int | None] = mapped_column(ForeignKey("findings.id"))
    requested_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    status: Mapped[RetrainStatus] = mapped_column(Enum(RetrainStatus, native_enum=False, length=32))
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    locked_by: Mapped[str | None] = mapped_column(String)
    locked_at: Mapped[datetime | None] = mapped_column(_TS)
    result_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"))
    requested_sim_day: Mapped[int]
    breach_sim_day: Mapped[int]
    released_sim_day: Mapped[int | None]
    release_reason: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)
    next_attempt_at: Mapped[datetime | None] = mapped_column(_TS)


# The monitoring logs are Core tables: they are written with COPY, never through the ORM.
# decision_log is range-partitioned on sim_day in migration 0003 (see ensure_partition).
decision_log = Table(
    "decision_log",
    Base.metadata,
    Column("sim_day", Integer, primary_key=True),
    Column("uetr", Text, primary_key=True),
    Column("event_time", _TS, nullable=False),
    Column("decision", Text, nullable=False),
    Column("score", Float),
    Column("model_name", Text),
    Column("model_version", Integer),
    Column("mode", Text, nullable=False),
    Column("rules_fired", ARRAY(Text), nullable=False),
    Column("features", ARRAY(Float), nullable=False),
    Column("amount_cents", BigInteger, nullable=False),
    Column("kafka_partition", Integer, nullable=False),
    Column("kafka_offset", BigInteger, primary_key=True),
)
shadow_log = Table(
    "shadow_log",
    Base.metadata,
    Column("sim_day", Integer, nullable=False),
    Column("uetr", Text, primary_key=True),
    Column("event_time", _TS, nullable=False),
    Column("model_name", Text, nullable=False),
    Column("model_version", Integer, primary_key=True),
    Column("score", Float, nullable=False),
    Column("would_decide", Text, nullable=False),
    Column("champion_version", Integer),
    Column("champion_decision", Text, nullable=False),
    Column("kafka_partition", Integer, nullable=False),
    Column("kafka_offset", BigInteger, primary_key=True),
    Index("ix_shadow_log_version_day", "model_version", "sim_day"),
)
label_log = Table(
    "label_log",
    Base.metadata,
    Column("uetr", Text, primary_key=True),
    Column("is_fraud", Boolean, nullable=False),
    Column("fraud_type", Text),
    Column("labelled_at", _TS, nullable=False),
    Column("label_sim_day", Integer, nullable=False),
    Column("source", Text, nullable=False),
)
dlq_log = Table(
    "dlq_log",
    Base.metadata,
    Column("sim_day", Integer, nullable=False),
    Column("error_code", Text, nullable=False),
    Column("kafka_partition", Integer, primary_key=True),
    Column("kafka_offset", BigInteger, primary_key=True),
)


def ensure_partition(conn: Connection, sim_day: int) -> None:
    n = int(sim_day)
    conn.execute(
        text(
            f"CREATE TABLE IF NOT EXISTS decision_log_d{n} "
            f"PARTITION OF decision_log FOR VALUES FROM ({n}) TO ({n + 1})"
        )
    )


def make_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)  # a Postgres restart costs no request


def audit(
    session: Session,
    *,
    actor: str,
    action: str,
    entity: str,
    entity_id: int,
    payload: dict[str, Any],
) -> None:
    session.add(
        AuditLog(actor=actor, action=action, entity=entity, entity_id=entity_id, payload=payload)
    )


def add_unique(session: Session, row: Base) -> bool:
    """Add a row and flush it. False, with the session still usable, when its unique key is taken,
    including by a transaction that commits while this one waits for the key."""
    try:
        with session.begin_nested():
            session.add(row)
    except IntegrityError as e:
        if not isinstance(e.orig, UniqueViolation):
            raise
        return False
    return True


ALLOWED: Mapping[Status, frozenset[Status]] = {
    Status.SUBMITTED: frozenset({Status.IN_VALIDATION}),
    # REJECTED: a version whose files or world make every validate run stop
    Status.IN_VALIDATION: frozenset(
        {Status.VALIDATED_PASS, Status.VALIDATED_FAIL, Status.REJECTED}
    ),
    Status.VALIDATED_PASS: frozenset({Status.APPROVED, Status.REJECTED}),
    Status.VALIDATED_FAIL: frozenset({Status.REJECTED}),
    Status.APPROVED: frozenset({Status.DEPLOYED, Status.RETIRED}),
    Status.REJECTED: frozenset(),
    Status.DEPLOYED: frozenset({Status.RETIRED}),
    Status.RETIRED: frozenset(),
}


class TransitionError(Exception):
    pass


def transition(
    session: Session,
    version: ModelVersion,
    to: Status,
    *,
    actor: str,
    payload: dict[str, Any] | None = None,
) -> None:
    """Move `version` to `to` (spec 10.4) and audit it. Does not commit."""
    start = version.status
    if to not in ALLOWED[start]:
        raise TransitionError(f"{start.value} -> {to.value} is not an allowed transition")
    version.status = to
    audit(
        session,
        actor=actor,
        action="version.transition",
        entity="model_version",
        entity_id=version.id,
        payload={"from": start.value, "to": to.value, **(payload or {})},
    )


def lifecycle_event(
    session: Session, *, version: ModelVersion, action: LifecycleAction, actor: str
) -> dict[str, Any]:
    """Add a lifecycle_event.v1 to the outbox and return it. Flushes; does not commit."""
    name = session.get_one(Model, version.model_id).name
    event = {
        "event_id": str(uuid.uuid4()),
        "model_name": name,
        "model_version": version.version,
        "action": action.value,
        "artifact_sha256": version.artifact_sha256,
        "at_wall": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "actor": actor,
    }
    session.add(LifecycleEvent(event=event))
    session.flush()
    return event
