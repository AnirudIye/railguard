from collections.abc import Callable

import alembic.command
import jsonschema
import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rg_common.contracts import load_schema
from rg_common.inventory import (
    Deployment,
    DeploymentMode,
    LifecycleAction,
    LifecycleEvent,
    ModelVersion,
    Status,
    lifecycle_event,
)
from rg_common.models import LifecycleEventV1
from rg_wb.db import alembic_config, upgrade


def test_upgrade_adds_the_m6_tables(db_url: str) -> None:
    names = set(inspect(create_engine(db_url)).get_table_names())
    assert {"deployments", "lifecycle_events", "shadow_comparisons"} <= names


def test_lifecycle_event_matches_its_schema(session: Session, version_in) -> None:  # type: ignore[no-untyped-def]
    v = version_in(Status.APPROVED)
    event = lifecycle_event(
        session, version=v, action=LifecycleAction.PROMOTED_SHADOW, actor="anirud.validator"
    )
    jsonschema.Draft202012Validator(load_schema("lifecycle_event")).validate(event)
    LifecycleEventV1.model_validate(event)
    row = session.scalars(select(LifecycleEvent)).one()
    assert row.published_at is None
    assert row.event == event


def test_a_lifecycle_event_is_only_kept_if_the_caller_commits(
    session: Session, version_in: Callable[[Status], ModelVersion]
) -> None:
    v = version_in(Status.APPROVED)
    lifecycle_event(session, version=v, action=LifecycleAction.RETIRED, actor="anirud.validator")
    session.rollback()
    assert session.scalar(select(func.count()).select_from(LifecycleEvent)) == 0


def test_a_model_has_one_open_deployment_of_each_mode(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    def deploy(mode: DeploymentMode) -> None:
        session.add(Deployment(model_id=approved_v2.model_id, version_id=approved_v2.id, mode=mode,
                               promoted_by="x"))  # fmt: skip
        session.flush()

    deploy(DeploymentMode.SHADOW)  # the other mode is free
    with pytest.raises(IntegrityError, match="uq_deployments_one_open"):
        deploy(DeploymentMode.CHAMPION)


def test_0004_fills_in_the_model_of_an_existing_deployment(
    db_url: str, session: Session, champion_v1: ModelVersion
) -> None:
    model_id = champion_v1.model_id
    session.close()
    alembic.command.downgrade(alembic_config(db_url), "0003")
    upgrade(db_url)
    assert session.execute(text("SELECT model_id FROM deployments")).scalar_one() == model_id
