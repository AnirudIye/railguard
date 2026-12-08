import jsonschema
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from rg_common.contracts import load_schema
from rg_common.inventory import LifecycleAction, LifecycleEvent, Status, lifecycle_event
from rg_common.models import LifecycleEventV1


def test_upgrade_adds_the_m6_tables(db_url: str) -> None:
    names = set(inspect(create_engine(db_url)).get_table_names())
    assert {"deployments", "lifecycle_events", "shadow_comparisons"} <= names
    assert not {"monitoring_runs", "retrain_requests", "decision_log"} & names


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
