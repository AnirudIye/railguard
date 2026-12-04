import alembic.command
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from rg_common.inventory import Level, Model, audit, make_engine
from rg_wb.db import alembic_config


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
    assert not {"deployments", "monitoring_runs", "retrain_requests", "decision_log"} & names  # D2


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
