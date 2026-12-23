from collections.abc import Callable
from unittest.mock import MagicMock

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rg_common.inventory import (
    ALLOWED,
    AuditLog,
    Level,
    ModelVersion,
    Status,
    TransitionError,
    transition,
)
from rg_wb.suite import CATALOGUE
from rg_wb.tiers import TIER_RULES, required, tier_for

PAIRS = [(a, b) for a in Status for b in Status]


def audit_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(AuditLog)) or 0


@pytest.mark.parametrize(("start", "to"), PAIRS)
def test_every_transition_is_allowed_or_refused(
    session: Session, version_in: Callable[[Status], ModelVersion], start: Status, to: Status
) -> None:
    v = version_in(start)
    before = audit_count(session)
    if to in ALLOWED[start]:
        transition(session, v, to, actor="anirud.validator")
        assert v.status is to and audit_count(session) == before + 1
    else:
        with pytest.raises(TransitionError, match=f"{start.value} -> {to.value}"):
            transition(session, v, to, actor="anirud.validator")
        assert v.status is start and audit_count(session) == before


def test_audit_row_carries_from_to_and_payload(
    session: Session, version_in: Callable[[Status], ModelVersion]
) -> None:
    v = version_in(Status.SUBMITTED)
    transition(session, v, Status.IN_VALIDATION, actor="anirud.validator", payload={"run": 7})
    row = session.scalars(select(AuditLog).where(AuditLog.action == "version.transition")).one()
    assert row.payload == {"from": "SUBMITTED", "to": "IN_VALIDATION", "run": 7}


def test_allowed_table_is_d3() -> None:
    assert sum(len(t) for t in ALLOWED.values()) == 10
    assert Status.REJECTED in ALLOWED[Status.IN_VALIDATION]  # one that can't be validated
    assert Status.REJECTED not in ALLOWED[Status.APPROVED]


@given(st.lists(st.sampled_from(list(Status)), max_size=12))
def test_random_walks_only_take_allowed_steps(steps: list[Status]) -> None:
    v = ModelVersion(status=Status.SUBMITTED)
    for to in steps:
        start = v.status
        try:
            transition(MagicMock(), v, to, actor="x")
        except TransitionError:
            assert to not in ALLOWED[start] and v.status is start
        else:
            assert to in ALLOWED[start] and v.status is to


@pytest.mark.parametrize(
    ("mat", "cx", "tier"),
    [
        ("HIGH", "HIGH", 1),
        ("HIGH", "MEDIUM", 1),
        ("HIGH", "LOW", 2),
        ("MEDIUM", "HIGH", 1),
        ("MEDIUM", "MEDIUM", 2),
        ("MEDIUM", "LOW", 3),
        ("LOW", "HIGH", 2),
        ("LOW", "MEDIUM", 3),
        ("LOW", "LOW", 3),
    ],
)
def test_tier_matrix(mat: str, cx: str, tier: int) -> None:
    assert tier_for(Level[mat], Level[cx]) == tier


def test_tier_test_selection() -> None:
    assert required("ROB-001", 1) and not required("ROB-001", 2) and not required("OPS-001", 2)
    assert required("PERF-001", 3) and required("PAR-001", 3) and not required("PERF-002", 3)
    assert required("DATA-004", 3) and required("CAL-001", 3) and not required("CAL-002", 3)
    assert required("FAIR-001", 2) and required("DOC-001", 2)
    assert required("PERF-002", 2) and required("PAR-002", 1)
    assert TIER_RULES[1].revalidate_days == 90 and TIER_RULES[1].shadow_days == 3
    assert [TIER_RULES[t].revalidate_days for t in (2, 3)] == [180, 365]
    assert [TIER_RULES[t].shadow_days for t in (2, 3)] == [1, 0]
    assert [TIER_RULES[t].monitoring for t in (1, 2, 3)] == ["daily", "weekly", "monthly"]
    assert [t for t in CATALOGUE if not required(t, 1)] == []
    assert [t for t in CATALOGUE if not required(t, 2)] == ["ROB-001", "ROB-002", "OPS-001"]
    assert [t for t in CATALOGUE if required(t, 3)] == [
        "DATA-001", "DATA-002", "DATA-003", "DATA-004", "DATA-005",
        "PERF-001", "CAL-001", "PAR-001",
    ]  # fmt: skip


def test_the_tier_rules_cannot_be_changed() -> None:
    with pytest.raises(TypeError):
        TIER_RULES[1] = TIER_RULES[3]  # type: ignore[index]
