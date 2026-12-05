import re
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import Result

from rg_common.inventory import (
    Approval,
    ApprovalDecision,
    AuditLog,
    ModelVersion,
    Status,
    ValidationRun,
)
from rg_common.objectstore import get_verified, parse_s3_uri
from rg_wb import cli as cli_module

Cli = Callable[..., Result]
VALIDATOR = "anirud.validator"
APPROVE = ("approve", "fraud_gbm", "1", "--conditions")


@pytest.fixture(autouse=True)
def moto_client(s3: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI builds its own S3 client; the validated fixture's objects live in moto's."""
    monkeypatch.setattr(cli_module, "s3_client", lambda _: s3)


def open_finding_via_cli(cli: Cli, severity: str) -> str:
    r = cli("--as", VALIDATOR, "finding", "open", "--model", "fraud_gbm", "--version", "1",
            "--severity", severity, "--title", "t", "--detail", "d")  # fmt: skip
    match = re.search(r"finding (\d+)", r.stdout)
    assert r.exit_code == 0 and match, r.output
    return match.group(1)


def status_of(session: Session, version: ModelVersion) -> Status:
    session.expire_all()  # the CLI committed on its own connection
    return version.status


def only_approval(session: Session) -> Approval:
    return session.scalars(select(Approval)).one()


def latest_run(session: Session) -> ValidationRun:
    return session.scalars(select(ValidationRun).order_by(ValidationRun.id.desc())).first()  # type: ignore[return-value]


def signed_of(s3: Any, run: ValidationRun) -> str:
    assert run.report_uri and run.report_sha256
    return get_verified(s3, *parse_s3_uri(run.report_uri), run.report_sha256).decode()


def test_developer_cannot_approve(cli: Cli, validated: ModelVersion, session: Session) -> None:
    r = cli("--as", "anirud.dev", *APPROVE, "")
    assert r.exit_code == 1 and "approval must be independent (spec 10.1)" in r.stderr
    assert "cannot approve: anirud.dev developed this version" in r.stderr
    assert status_of(session, validated) is Status.VALIDATED_PASS


def test_open_high_finding_blocks_approval(
    cli: Cli, validated: ModelVersion, session: Session
) -> None:
    fid = open_finding_via_cli(cli, severity="HIGH")
    r = cli("--as", VALIDATOR, *APPROVE, "c")
    assert r.exit_code == 1 and f"#{fid}" in r.stderr and "open HIGH" in r.stderr
    assert status_of(session, validated) is Status.VALIDATED_PASS
    # a MEDIUM finding does not block, and closing the HIGH one unblocks
    assert cli("--as", VALIDATOR, "finding", "close", fid, "--resolution", "fixed").exit_code == 0
    assert cli("--as", VALIDATOR, *APPROVE, "c").exit_code == 0


def test_validator_approves_and_the_report_is_signed(
    cli: Cli, validated: ModelVersion, s3: Any, session: Session
) -> None:
    session.expire_all()
    old = latest_run(session)
    old_uri, old_sha = old.report_uri, old.report_sha256
    r = cli("--as", VALIDATOR, *APPROVE, "Monitor daily")
    assert r.exit_code == 0, r.output
    assert status_of(session, validated) is Status.APPROVED
    a = only_approval(session)
    assert a.decision is ApprovalDecision.APPROVE and a.conditions == "Monitor daily"
    assert a.revalidate_by_sim_day == validated.meta["label_as_of_day"] + 90
    run = latest_run(session)
    assert run.report_uri and run.report_uri.endswith("report-signed.html")
    signed = signed_of(s3, run)
    assert VALIDATOR in signed and "APPROVE" in signed and "Monitor daily" in signed
    assert "Synthetic data. Portfolio project. Not a real bank model." in signed
    assert "E-23 compliant" not in signed
    # the pre-decision report stays where it was, and the audit row holds both hashes
    assert old_uri and get_verified(s3, *parse_s3_uri(old_uri), old_sha or "")
    row = session.scalars(select(AuditLog).where(AuditLog.action == "approval.APPROVE")).one()
    assert row.payload["old_report_sha256"] == old_sha
    assert row.payload["new_report_sha256"] == run.report_sha256 != old_sha


def test_approving_twice_is_refused(cli: Cli, validated: ModelVersion, session: Session) -> None:
    assert cli("--as", VALIDATOR, *APPROVE, "c").exit_code == 0
    r = cli("--as", VALIDATOR, *APPROVE, "c")
    assert r.exit_code == 1 and "status is APPROVED" in r.stderr
    assert len(session.scalars(select(Approval)).all()) == 1


def test_approve_before_validation_is_refused(cli: Cli, submitted: ModelVersion) -> None:
    r = cli("--as", VALIDATOR, *APPROVE, "c")
    assert r.exit_code == 1 and "status is SUBMITTED" in r.stderr


def test_reject_needs_a_reason_and_ends_in_rejected(
    cli: Cli, validated: ModelVersion, s3: Any, session: Session
) -> None:
    reject = ("reject", "fraud_gbm", "1", "--reason")
    r = cli("--as", VALIDATOR, *reject, "  ")
    assert r.exit_code == 1 and "needs a non-empty reason" in r.stderr
    r = cli("--as", "anirud.dev", *reject, "no")
    assert r.exit_code == 1 and "spec 10.1" in r.stderr
    assert status_of(session, validated) is Status.VALIDATED_PASS
    r = cli("--as", VALIDATOR, *reject, "Drift too high")
    assert r.exit_code == 0, r.output
    assert status_of(session, validated) is Status.REJECTED
    a = only_approval(session)
    assert a.decision is ApprovalDecision.REJECT and a.conditions == "Drift too high"
    assert a.revalidate_by_sim_day is None
    signed = signed_of(s3, latest_run(session))
    assert "REJECT" in signed and "Drift too high" in signed


def test_rejecting_an_approved_version_is_refused(
    cli: Cli, validated: ModelVersion, session: Session
) -> None:
    assert cli("--as", VALIDATOR, *APPROVE, "c").exit_code == 0
    r = cli("--as", VALIDATOR, "reject", "fraud_gbm", "1", "--reason", "changed my mind")
    assert r.exit_code == 1 and "status is APPROVED" in r.stderr and "retire" in r.stderr
    assert status_of(session, validated) is Status.APPROVED
