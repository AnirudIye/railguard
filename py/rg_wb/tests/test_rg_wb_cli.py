import re
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import Result

from rg_common.inventory import AuditLog, Level, Model, ModelVersion, Severity
from rg_wb.actions import ActionError, close_finding, open_finding, register_model
from rg_wb.identity import IdentityError

Cli = Callable[..., Result]
REGISTER = ("model", "register", "--name", "fraud_gbm", "--purpose", "p",
            "--materiality", "HIGH", "--complexity", "HIGH")  # fmt: skip


def open_finding_via_cli(cli: Cli, severity: str = "MEDIUM") -> str:
    r = cli("--as", "anirud.validator", "finding", "open", "--model", "fraud_gbm", "--version", "1",
            "--severity", severity, "--title", "t", "--detail", "d")  # fmt: skip
    assert r.exit_code == 0, r.stderr
    match = re.search(r"finding (\d+)", r.stdout)
    assert match
    return match.group(1)


def test_register_sets_tier_and_audits(cli: Cli) -> None:
    r = cli("--as", "anirud.dev", *REGISTER)
    assert r.exit_code == 0 and "Tier 1" in r.stdout
    assert "model.register" in cli("audit", "tail").stdout


def test_register_twice_is_refused(cli: Cli) -> None:
    assert cli("--as", "anirud.dev", *REGISTER).exit_code == 0
    r = cli("--as", "anirud.dev", *REGISTER)
    assert r.exit_code == 1 and "already registered" in r.stderr


def test_two_registrations_of_a_name_at_once_leave_one(
    session: Session, race: Callable[..., Any]
) -> None:
    def register(s: Session) -> Model:
        return register_model(s, actor="anirud.dev", name="fraud_gbm", purpose="p",
                              materiality=Level.HIGH, complexity=Level.HIGH)  # fmt: skip

    register(session)
    with pytest.raises(ActionError, match="already registered"):
        race(register)


def test_finding_close_needs_a_resolution_and_an_independent_closer(
    cli: Cli, submitted: ModelVersion
) -> None:
    fid = open_finding_via_cli(cli, severity="MEDIUM")
    r = cli("--as", "anirud.validator", "finding", "close", fid, "--resolution", "")
    assert r.exit_code == 1 and "resolution" in r.stderr
    r = cli("--as", "anirud.dev", "finding", "close", fid, "--resolution", "fixed")
    assert r.exit_code == 1 and "spec 10.1" in r.stderr
    r = cli("--as", "anirud.validator", "finding", "close", fid, "--resolution", "fixed")
    assert r.exit_code == 0
    assert "CLOSED" in cli("finding", "list", "--status", "CLOSED").stdout
    r = cli("--as", "anirud.validator", "finding", "close", fid, "--resolution", "again")
    assert r.exit_code == 1 and f"finding {fid} is already closed" in r.stderr


def test_finding_commands_refuse_what_is_not_there(cli: Cli, submitted: ModelVersion) -> None:
    r = cli("--as", "anirud.validator", "finding", "close", "99", "--resolution", "fixed")
    assert r.exit_code == 1 and "no finding 99" in r.stderr
    r = cli("--as", "anirud.validator", "finding", "open", "--model", "fraud_gbm", "--version", "9",
            "--severity", "HIGH", "--title", "t", "--detail", "d")  # fmt: skip
    assert r.exit_code == 1 and "fraud_gbm has no version 9" in r.stderr
    r = cli("finding", "list", "--version", "1")
    assert r.exit_code == 1 and "--version needs --model" in r.stderr


def test_a_model_level_finding_is_not_closed_by_the_models_owner(
    session: Session, registered: Model
) -> None:
    f = open_finding(session, actor="anirud.validator", model=registered, version=None,
                     severity=Severity.LOW, title="t", detail="d")  # fmt: skip
    with pytest.raises(IdentityError, match="spec 10.1"):
        close_finding(session, actor=registered.owner, finding_id=f.id, resolution="fixed")


def test_two_closings_of_one_finding_take_turns(
    session: Session, registered: Model, race: Callable[[Callable[[Session], Any]], Any]
) -> None:
    """The second one waits, then sees that the finding is closed: one resolution stands."""
    fid = open_finding(session, actor="anirud.validator", model=registered, version=None,
                       severity=Severity.LOW, title="t", detail="d").id  # fmt: skip
    session.commit()
    close_finding(session, actor="anirud.validator", finding_id=fid, resolution="fixed")
    with pytest.raises(ActionError, match="already closed"):
        race(lambda other: close_finding(
            other, actor="anirud.validator", finding_id=fid, resolution="fixed twice"))  # fmt: skip
    assert session.scalars(
        select(AuditLog.payload).where(AuditLog.action == "finding.close")
    ).all() == [{"resolution": "fixed"}]


def test_opening_and_closing_a_finding_are_audited(
    cli: Cli, submitted: ModelVersion, session: Session
) -> None:
    fid = open_finding_via_cli(cli, severity="LOW")
    cli("--as", "anirud.validator", "finding", "close", fid, "--resolution", "fixed")
    opened, closed = session.scalars(
        select(AuditLog).where(AuditLog.entity == "finding").order_by(AuditLog.id)
    )
    assert (opened.action, opened.actor, opened.entity_id) == (
        "finding.open", "anirud.validator", int(fid))  # fmt: skip
    assert opened.payload == {"severity": "LOW", "title": "t", "version": 1}
    assert (closed.action, closed.entity_id) == ("finding.close", int(fid))
    assert closed.payload == {"resolution": "fixed"}


def test_version_list_and_show(cli: Cli, submitted: ModelVersion) -> None:
    assert "SUBMITTED" in cli("version", "list", "fraud_gbm").stdout
    open_finding_via_cli(cli, severity="HIGH")
    shown = cli("version", "show", "fraud_gbm", "1").stdout
    assert submitted.artifact_sha256[:12] in shown and "HIGH" in shown


@pytest.mark.parametrize("name", ["../x", "a/b", "Fraud_GBM", "1model", ""])
def test_register_refuses_a_name_unfit_for_paths(cli: Cli, name: str) -> None:
    r = cli("--as", "anirud.dev", *REGISTER[:3], name, *REGISTER[4:])
    assert r.exit_code == 1 and "model name" in r.stderr


def test_unknown_identity_exits_1(cli: Cli) -> None:
    r = cli("--as", "mallory", *REGISTER)
    assert r.exit_code == 1 and "unknown identity" in r.stderr
    assert cli(*REGISTER).exit_code == 1  # no --as and no RG_IDENTITY


def test_audit_tail_refuses_a_count_below_1(cli: Cli) -> None:
    r = cli("audit", "tail", "-n", "-1")
    assert r.exit_code == 2 and "greater than or equal to 1" in r.stderr, r.output


def test_unknown_model_exits_1(cli: Cli) -> None:
    r = cli("version", "list", "nope")
    assert r.exit_code == 1 and "no model" in r.stderr
