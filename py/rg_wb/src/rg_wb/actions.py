"""Workbench actions. They add and flush but never commit; the caller owns the transaction."""

import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from rg_common.inventory import (
    Finding,
    FindingSource,
    FindingStatus,
    Level,
    Model,
    ModelVersion,
    Severity,
    audit,
)
from rg_wb.identity import refuse_developer
from rg_wb.tiers import tier_for

# Model names become object keys and folders under rg_reports_dir, so nothing that leaves them.
MODEL_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")


class ActionError(Exception):
    pass


def register_model(
    session: Session, *, actor: str, name: str, purpose: str, materiality: Level, complexity: Level
) -> Model:
    if not MODEL_NAME.fullmatch(name):
        raise ActionError(
            f"model name {name!r} must be a lowercase letter, then up to 62 lowercase letters, "
            "digits or underscores"
        )
    if session.scalar(select(Model).where(Model.name == name)):
        raise ActionError(f"model {name!r} is already registered")
    model = Model(
        name=name,
        purpose=purpose,
        owner=actor,
        materiality=materiality,
        complexity=complexity,
        risk_tier=tier_for(materiality, complexity),
    )
    session.add(model)
    session.flush()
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
    version_id = None
    if version is not None:
        mv = session.scalar(
            select(ModelVersion).where(
                ModelVersion.model_id == model.id, ModelVersion.version == version
            )
        )
        if mv is None:
            raise ActionError(f"{model.name} has no version {version}")
        version_id = mv.id
    finding = Finding(
        model_id=model.id,
        version_id=version_id,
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
    finding = session.get(Finding, finding_id)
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
