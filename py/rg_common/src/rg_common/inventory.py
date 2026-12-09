"""The model inventory (spec 10.3): ORM tables, the audit helper and the engine factory.

Callers own the transaction; `audit` only adds its row to the session.
"""

import enum
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Engine,
    Enum,
    Float,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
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

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    mode: Mapped[DeploymentMode] = mapped_column(_enum(DeploymentMode))
    started_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(_TS)
    promoted_by: Mapped[str] = mapped_column(String)


class LifecycleEvent(Base):
    """The outbox: registry-api publishes unpublished rows in id order, then sets published_at."""

    __tablename__ = "lifecycle_events"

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


def make_engine(url: str) -> Engine:
    return create_engine(url)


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


ALLOWED: Mapping[Status, frozenset[Status]] = {
    Status.SUBMITTED: frozenset({Status.IN_VALIDATION}),
    Status.IN_VALIDATION: frozenset({Status.VALIDATED_PASS, Status.VALIDATED_FAIL}),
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
