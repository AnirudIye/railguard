import re
import webbrowser
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import Result

from rg_common.inventory import (
    Approval,
    ApprovalDecision,
    AuditLog,
    Finding,
    Model,
    ModelVersion,
    Status,
    ValidationRun,
)
from rg_common.objectstore import IntegrityError, get_verified, parse_s3_uri
from rg_common.settings import Settings
from rg_wb import actions
from rg_wb import cli as cli_module
from rg_wb.validate import validate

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


def test_the_signed_report_shows_the_findings_at_the_decision(
    cli: Cli, settings: Settings, session: Session, s3: Any, submitted: ModelVersion,
    stub_suite: Callable[..., None],
) -> None:  # fmt: skip
    stub_suite()
    submitted.dataset_sha256 = "0" * 64  # opens a HIGH finding while every test passes
    session.commit()
    validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    [high] = session.scalars(select(Finding)).all()
    assert "until the open HIGH findings (#" in signed_of(s3, latest_run(session))
    later = open_finding_via_cli(cli, severity="MEDIUM")
    r = cli("--as", VALIDATOR, "finding", "close", str(high.id), "--resolution", "Rebuilt it")
    assert r.exit_code == 0, r.output
    assert cli("--as", VALIDATOR, *APPROVE, "c").exit_code == 0
    session.expire_all()
    signed = signed_of(s3, latest_run(session))
    assert f"<tr><td>{high.id}</td><td>HIGH</td><td>CLOSED</td>" in signed
    assert "<td>Rebuilt it</td></tr>" in signed
    assert f"<tr><td>{later}</td><td>MEDIUM</td><td>OPEN</td>" in signed
    assert "Open findings: 1, of which 0 HIGH" in signed and "open HIGH findings (#" not in signed


def test_a_run_without_a_result_is_not_the_latest_run(
    cli: Cli, validated: ModelVersion, s3: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    session.add(ValidationRun(version_id=validated.id, validator=VALIDATOR, suite_version="1",
                              started_at=datetime.now(UTC)))  # fmt: skip
    session.commit()
    monkeypatch.setattr(webbrowser, "open", lambda _: True)
    assert "latest run: PASS" in cli("version", "show", "fraud_gbm", "1").stdout
    r = cli("report", "open", "fraud_gbm", "1")
    assert r.exit_code == 0 and "run-1/report.html" in r.stdout, r.output
    r = cli("--as", VALIDATOR, *APPROVE, "c")
    assert r.exit_code == 0, r.output
    session.expire_all()
    finished = session.get(ValidationRun, 1)
    assert finished and finished.report_uri and finished.report_uri.endswith("report-signed.html")


def test_approve_without_a_finished_run_is_an_action_error(
    version_in: Callable[[Status], ModelVersion], session: Session, s3: Any, settings: Settings
) -> None:
    version_in(Status.VALIDATED_PASS)
    with pytest.raises(actions.ActionError, match="no finished validation run"):
        actions.approve(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR,
                        conditions="c")  # fmt: skip


def test_a_failed_version_can_be_rejected_but_not_approved(
    cli: Cli, validated: ModelVersion, session: Session
) -> None:
    validated.status = Status.VALIDATED_FAIL
    session.commit()
    r = cli("--as", VALIDATOR, *APPROVE, "c")
    assert r.exit_code == 1 and "status is VALIDATED_FAIL" in r.stderr
    r = cli("--as", VALIDATOR, "reject", "fraud_gbm", "1", "--reason", "It failed")
    assert r.exit_code == 0, r.output
    assert status_of(session, validated) is Status.REJECTED


def test_a_version_that_cannot_be_validated_can_be_rejected(
    cli: Cli, submitted: ModelVersion, session: Session
) -> None:
    reject = ("reject", "fraud_gbm", "1", "--reason", "Its world is gone")
    r = cli("--as", VALIDATOR, *reject)
    assert r.exit_code == 1 and "status is SUBMITTED" in r.stderr
    submitted.status = Status.IN_VALIDATION  # as a run that failed leaves it
    session.commit()
    r = cli("--as", VALIDATOR, *APPROVE, "c")
    assert r.exit_code == 1 and "status is IN_VALIDATION" in r.stderr
    assert cli("--as", "anirud.dev", *reject).exit_code == 1
    r = cli("--as", VALIDATOR, *reject)
    assert r.exit_code == 0, r.output
    assert status_of(session, submitted) is Status.REJECTED
    a = only_approval(session)
    assert a.decision is ApprovalDecision.REJECT and a.conditions == "Its world is gone"
    row = session.scalars(select(AuditLog).where(AuditLog.action == "approval.REJECT")).one()
    assert row.payload["run_id"] is None and "new_report_sha256" not in row.payload


def test_two_decisions_at_once_leave_the_first(
    session: Session, s3: Any, settings: Settings, validated: ModelVersion,
    race: Callable[..., Any],
) -> None:  # fmt: skip
    actions.approve(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR,
                    conditions="c")  # fmt: skip
    with pytest.raises(actions.ActionError, match="status is APPROVED"):
        race(lambda other: actions.reject(
            other, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR, reason="no"
        ))  # fmt: skip
    assert only_approval(session).decision is ApprovalDecision.APPROVE
    assert status_of(session, validated) is Status.APPROVED


def test_a_changed_report_context_stops_the_decision_before_it_writes(
    session: Session, s3: Any, settings: Settings, validated: ModelVersion
) -> None:
    key = f"reports/fraud_gbm/1/run-{latest_run(session).id}/context.json"
    s3.put_object(Bucket="railguard", Key=key, Body=b"{}")
    with pytest.raises(IntegrityError, match="context.json"):
        actions.approve(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR,
                        conditions="c")  # fmt: skip
    session.commit()  # even a caller that carries on has nothing to commit
    assert session.scalars(select(Approval)).all() == []
    assert status_of(session, validated) is Status.VALIDATED_PASS


@pytest.mark.parametrize(("tier", "days"), [(1, 90), (2, 180), (3, 365)])
def test_the_revalidation_day_follows_the_tier(
    session: Session, s3: Any, settings: Settings, validated: ModelVersion, tier: int, days: int
) -> None:
    session.get_one(Model, validated.model_id).risk_tier = tier
    a = actions.approve(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR,
                        conditions="c")  # fmt: skip
    assert a.revalidate_by_sim_day == validated.meta["label_as_of_day"] + days


def test_the_sign_off_escapes_the_conditions(
    cli: Cli, validated: ModelVersion, s3: Any, session: Session
) -> None:
    assert cli("--as", VALIDATOR, *APPROVE, "<script>alert(1)</script> & more").exit_code == 0
    session.expire_all()
    signed = signed_of(s3, latest_run(session))
    assert "<script>alert" not in signed
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in signed
