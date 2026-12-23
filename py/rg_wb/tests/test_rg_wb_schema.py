import uuid

import alembic.command
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from rg_common.inventory import Level, LifecycleEvent, Model, audit, make_engine
from rg_wb.db import alembic_config, upgrade


def test_upgrade_creates_the_m5_tables(db_url: str) -> None:
    names = set(inspect(create_engine(db_url)).get_table_names())
    assert {
        "models",
        "model_versions",
        "validation_runs",
        "test_results",
        "findings",
        "approvals",
        "audit_log",
    } <= names


@pytest.mark.parametrize(
    "sql",
    ["update audit_log set actor = 'x'", "delete from audit_log", "truncate audit_log"],
)
def test_audit_log_is_append_only(db_url: str, sql: str) -> None:
    eng = make_engine(db_url)
    with Session(eng) as s, s.begin():
        audit(s, actor="anirud.dev", action="test", entity="models", entity_id=1, payload={})
    with pytest.raises(DBAPIError, match="append-only"), eng.begin() as c:
        c.execute(text(sql))
    with eng.connect() as c:
        assert c.execute(text("select count(*) from audit_log")).scalar() == 1


def test_a_change_and_its_audit_row_roll_back_together(db_url: str) -> None:
    eng = make_engine(db_url)
    with pytest.raises(RuntimeError), Session(eng) as s, s.begin():
        s.add(
            Model(
                name="m",
                purpose="p",
                owner="anirud.dev",
                materiality=Level.HIGH,
                complexity=Level.HIGH,
                risk_tier=1,
            )
        )
        audit(
            s, actor="anirud.dev", action="model.register", entity="models", entity_id=0, payload={}
        )
        raise RuntimeError
    with eng.connect() as c:
        assert c.execute(text("select count(*) from models")).scalar() == 0
        assert c.execute(text("select count(*) from audit_log")).scalar() == 0


def test_orm_matches_the_migrations(db_url: str) -> None:
    alembic.command.check(alembic_config(db_url))  # raises if autogenerate finds a difference


def test_every_migration_downgrades_and_upgrades_again(pg_template: str) -> None:
    name = f"rg_{uuid.uuid4().hex}"
    admin = create_engine(pg_template, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE {name}"))
    url = make_url(pg_template).set(database=name).render_as_string(hide_password=False)
    upgrade(url)
    alembic.command.downgrade(alembic_config(url), "base")
    eng = create_engine(url)
    assert inspect(eng).get_table_names() == ["alembic_version"]
    eng.dispose()
    upgrade(url)
    alembic.command.check(alembic_config(url))
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()


@pytest.mark.parametrize("tier", [0, 4])
def test_a_risk_tier_outside_1_to_3_is_refused(session: Session, tier: int) -> None:
    session.add(Model(name="m", purpose="p", owner="o", materiality=Level.HIGH,
                      complexity=Level.HIGH, risk_tier=tier))  # fmt: skip
    with pytest.raises(IntegrityError, match="ck_models_risk_tier"):
        session.flush()


def test_an_event_the_publisher_could_not_key_is_refused(session: Session) -> None:
    session.add(LifecycleEvent(event={"action": "RETIRED"}))
    with pytest.raises(IntegrityError, match="ck_lifecycle_events_model_name"):
        session.flush()
