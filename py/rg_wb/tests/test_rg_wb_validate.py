import hashlib
import json
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

import joblib
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from typer.testing import Result

from rg_common.inventory import (
    AuditLog,
    Finding,
    FindingSource,
    FindingStatus,
    ModelVersion,
    RunResult,
    Severity,
    Status,
    TestResult,
    TestStatus,
    ValidationRun,
    transition,
)
from rg_common.objectstore import IntegrityError, get_verified, parse_s3_uri
from rg_common.settings import Settings
from rg_wb import cli as cli_module
from rg_wb import validate as validate_module
from rg_wb.actions import ActionError
from rg_wb.evidence import submitted_sha256
from rg_wb.identity import IdentityError
from rg_wb.report.render import render_pdf
from rg_wb.suite import load_thresholds
from rg_wb.validate import validate

BANNER = "Synthetic data. Portfolio project. Not a real bank model."
SECTIONS = ["Cover", "Summary", "Model description", "Data", "Test results", "Charts", "Findings",
            "Limitations", "Conditions of approval", "Sign-off", "Appendix"]  # fmt: skip
VALIDATOR = "anirud.validator"
StubSuite = Callable[..., None]
SubmitEval = Callable[..., ModelVersion]
Cli = Callable[..., Result]


def count(session: Session, table: type[Any], **where: Any) -> int:
    return int(session.scalar(select(func.count()).select_from(table).filter_by(**where)) or 0)


def audits(session: Session) -> list[AuditLog]:
    return list(session.scalars(select(AuditLog).order_by(AuditLog.id)))


def transitions(session: Session) -> list[tuple[str, str]]:
    return [
        (a.payload["from"], a.payload["to"])
        for a in audits(session)
        if a.action == "version.transition"
    ]


def open_findings(session: Session) -> list[Finding]:
    return list(
        session.scalars(
            select(Finding).where(Finding.status == FindingStatus.OPEN).order_by(Finding.id)
        )
    )


def runs(session: Session) -> list[ValidationRun]:
    return list(session.scalars(select(ValidationRun).order_by(ValidationRun.id)))


def status_of(version: ModelVersion) -> Status:
    return version.status  # read through a call, so mypy doesn't narrow it across commits


def boom(*_: Any, **__: Any) -> NoReturn:
    raise RuntimeError("crashed partway")


def report_of(s3: Any, run: ValidationRun) -> str:
    assert run.report_uri and run.report_sha256
    return get_verified(s3, *parse_s3_uri(run.report_uri), run.report_sha256).decode()


def test_validate_passes_the_small_model(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion, stub_suite: StubSuite
) -> None:
    stub_suite()
    run = validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert run.result is RunResult.PASS and submitted.status is Status.VALIDATED_PASS
    assert count(session, TestResult, run_id=run.id) == 22
    assert run.finished_at is not None and run.summary is not None
    assert run.summary["counts"] == {"PASS": 22}
    assert run.summary["mismatches"] == [] and run.summary["dataset_matches"] is True
    html = report_of(s3, run)
    assert BANNER in html and "E-23 compliant" not in html
    assert sorted(positions := [html.index(f"<h2>{t}</h2>") for t in SECTIONS]) == positions
    assert [a.action for a in audits(session)][-1] == "version.transition"
    assert transitions(session) == [
        ("SUBMITTED", "IN_VALIDATION"),
        ("IN_VALIDATION", "VALIDATED_PASS"),
    ]
    assert open_findings(session) == []
    # The context for the re-render at the decision (D11), and the local copy.
    key = parse_s3_uri(run.report_uri or "")[1]
    assert key == f"reports/fraud_gbm/1/run-{run.id}/report.html"
    context_key = key.replace("report.html", "context.json")
    context = json.loads(get_verified(s3, "railguard", context_key, run.summary["context_sha256"]))
    assert "report_pdf_sha256" not in run.summary  # the rg_wb tests stub the PDF out
    assert context["run"]["id"] == run.id and len(context["charts"]) == 6
    assert (settings.rg_reports_dir / f"fraud_gbm/1/run-{run.id}/report.html").read_text() == html
    with pytest.raises(ActionError, match="VALIDATED_PASS"):
        validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)


def test_the_audit_trail_says_when_the_verdict_came_not_when_the_run_began(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion,
    stub_suite: StubSuite, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    stub_suite("CAL-001")  # a FAIL, so a finding is opened too
    suite = vars(validate_module)["run_suite"]
    done: list[datetime] = []

    def timed(*args: Any) -> Any:
        outcomes = suite(*args)
        done.append(session.scalars(select(func.clock_timestamp())).one())
        return outcomes

    monkeypatch.setattr(validate_module, "run_suite", timed)
    strict = load_thresholds() | {"CAL-001": {"slope": [5.0, 6.0], "intercept_abs_max": 0.5}}
    validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR, thresholds=strict)
    assert audits(session)[-1].action == "version.transition" and audits(session)[-1].at > done[0]
    assert open_findings(session)[0].opened_at > done[0]


def test_a_fail_opens_a_high_finding_and_fails_the_version(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion, stub_suite: StubSuite
) -> None:
    stub_suite("CAL-001")  # the real CAL-001, under the thresholds validate passes it
    strict = load_thresholds() | {"CAL-001": {"slope": [5.0, 6.0], "intercept_abs_max": 0.5}}
    run = validate(
        session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR, thresholds=strict
    )
    assert run.result is RunResult.FAIL and submitted.status is Status.VALIDATED_FAIL
    found = open_findings(session)
    assert [(f.severity, f.title[:7]) for f in found] == [(Severity.HIGH, "CAL-001")]
    assert found[0].source is FindingSource.VALIDATION and found[0].version_id == submitted.id
    assert "[5.0, 6.0]" in found[0].detail
    stored = session.scalars(
        select(TestResult).where(TestResult.run_id == run.id, TestResult.test_id == "CAL-001")
    ).one()
    assert stored.threshold == "slope in [5.0, 6.0] and |intercept| <= 0.5"
    assert stored.details is not None and "threshold" not in stored.details
    assert run.summary is not None and run.summary["counts"] == {"PASS": 21, "FAIL": 1}


def test_a_warn_opens_a_medium_finding(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion, stub_suite: StubSuite
) -> None:
    stub_suite("STAB-001")
    thresholds = load_thresholds()
    lowered = thresholds | {"STAB-001": thresholds["STAB-001"] | {"warn": 0.0}}
    run = validate(
        session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR, thresholds=lowered
    )
    assert run.result is RunResult.PASS and submitted.status is Status.VALIDATED_PASS
    assert [(f.severity, f.title[:8]) for f in open_findings(session)] == [
        (Severity.MEDIUM, "STAB-001")
    ]


def test_validate_refuses_the_developer(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion, stub_suite: StubSuite
) -> None:
    stub_suite()
    with pytest.raises(IdentityError, match="spec 10.1"):
        validate(session, s3, settings, name="fraud_gbm", version=1, actor="anirud.dev")
    assert submitted.status is Status.SUBMITTED and count(session, ValidationRun) == 0


def test_validate_after_a_crash_resumes(  # Review Focus 1
    settings: Settings,
    session: Session,
    s3: Any,
    submitted: ModelVersion,
    stub_suite: StubSuite,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_suite()
    with monkeypatch.context() as m:
        m.setattr(validate_module, "gather", boom)
        with pytest.raises(RuntimeError, match="crashed partway"):
            validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert status_of(submitted) is Status.IN_VALIDATION and count(session, Finding) == 0
    [crashed] = runs(session)
    assert crashed.result is None and crashed.finished_at is None
    assert count(session, TestResult) == 0
    error = audits(session)[-1]
    assert (error.action, error.actor) == ("validation.error", VALIDATOR)
    assert (error.entity, error.entity_id) == ("validation_run", crashed.id)
    assert error.payload == {
        "model": "fraud_gbm", "version": 1, "error": "RuntimeError: crashed partway",
    }  # fmt: skip
    run = validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert run.result is RunResult.PASS and status_of(submitted) is Status.VALIDATED_PASS
    assert count(session, TestResult) == 22 and count(session, TestResult, run_id=run.id) == 22
    assert [r.result for r in runs(session)] == [None, RunResult.PASS]
    # D3: the resumed run moves on from IN_VALIDATION without a second transition into it.
    assert transitions(session) == [
        ("SUBMITTED", "IN_VALIDATION"),
        ("IN_VALIDATION", "VALIDATED_PASS"),
    ]


def test_a_version_whose_world_folder_is_missing_can_be_rejected(  # Review Focus 1
    cli: Cli, session: Session, s3: Any, submitted: ModelVersion, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setattr(cli_module, "s3_client", lambda _: s3)
    monkeypatch.setenv("RG_RUNS_DIR", str(tmp_path / "no-world"))
    r = cli("--as", VALIDATOR, "validate", "fraud_gbm", "1")
    assert r.exit_code == 1 and f"{tmp_path / 'no-world'}" in r.stderr, r.output
    session.expire_all()
    assert status_of(submitted) is Status.IN_VALIDATION
    error = audits(session)[-1]
    assert error.action == "validation.error" and "set RG_RUNS_DIR" in error.payload["error"]
    r = cli("--as", VALIDATOR, "reject", "fraud_gbm", "1", "--reason", "Its world is gone")
    assert r.exit_code == 0, r.output
    session.expire_all()
    assert status_of(submitted) is Status.REJECTED


def test_a_missing_scorer_exits_1_and_leaves_the_run_to_resume(  # Review Focus 1
    cli: Cli, settings: Settings, session: Session, s3: Any, submitted: ModelVersion,
    stub_suite: StubSuite, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    stub_suite("PAR-002")  # the real PAR-002, which runs the scorer
    monkeypatch.setattr(cli_module, "s3_client", lambda _: s3)
    monkeypatch.setenv("RG_RUNS_DIR", str(settings.rg_runs_dir))
    monkeypatch.setenv("RG_SCORER_CMD", "/nonexistent/scorer")
    r = cli("--as", VALIDATOR, "validate", "fraud_gbm", "1")
    assert r.exit_code == 1 and "can't run '/nonexistent/scorer'" in r.stderr, r.output
    session.expire_all()
    assert status_of(submitted) is Status.IN_VALIDATION and count(session, Finding) == 0
    [crashed] = runs(session)
    assert crashed.result is None and count(session, TestResult) == 0


def test_a_model_joblib_changed_after_submit_stops_validate(  # Review Focus 3
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion,
    stub_suite: StubSuite, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    stub_suite()
    s3.put_object(Bucket="railguard", Key="models/fraud_gbm/1/model.joblib", Body=b"not the model")
    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("unpickled"))
    with pytest.raises(IntegrityError, match="model.joblib"):
        validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert status_of(submitted) is Status.IN_VALIDATION and count(session, Finding) == 0
    [crashed] = runs(session)
    assert crashed.result is None and count(session, TestResult) == 0


def test_a_crash_while_writing_the_results_leaves_none_of_them(
    settings: Settings,
    session: Session,
    s3: Any,
    submitted: ModelVersion,
    stub_suite: StubSuite,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_suite("CAL-001")  # a FAIL, so a finding is opened before the upload crashes
    monkeypatch.setattr(validate_module, "put_bytes", boom)
    with pytest.raises(RuntimeError, match="crashed partway"):
        validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert count(session, TestResult) == 0 and count(session, Finding) == 0
    assert submitted.status is Status.IN_VALIDATION
    [crashed] = runs(session)
    assert crashed.result is None and crashed.summary is None and crashed.report_uri is None
    assert [a.action for a in audits(session)] == [
        "version.submit",
        "version.transition",
        "validation.start",
        "validation.error",
    ]


def test_a_crash_after_the_verdict_leaves_the_version_in_validation(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion,
    stub_suite: StubSuite, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    stub_suite()

    def move_then_crash(*args: Any, **kwargs: Any) -> None:
        transition(*args, **kwargs)
        if args[2] is Status.VALIDATED_PASS:
            boom()

    monkeypatch.setattr(validate_module, "transition", move_then_crash)
    with pytest.raises(RuntimeError, match="crashed partway"):
        validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert status_of(submitted) is Status.IN_VALIDATION
    assert transitions(session) == [("SUBMITTED", "IN_VALIDATION")]
    assert count(session, TestResult) == 0


def test_of_two_runs_at_once_only_the_first_to_finish_counts(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion,
    stub_suite: StubSuite, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    stub_suite()
    suite = vars(validate_module)["run_suite"]

    def overtaken(*args: Any) -> Any:
        monkeypatch.setattr(validate_module, "run_suite", suite)
        with Session(session.get_bind()) as other:
            validate(other, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
        return suite(*args)

    monkeypatch.setattr(validate_module, "run_suite", overtaken)
    with pytest.raises(ActionError, match="VALIDATED_PASS.*records nothing"):
        validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert [r.result for r in runs(session)] == [None, RunResult.PASS]
    assert count(session, TestResult) == 22
    assert transitions(session) == [
        ("SUBMITTED", "IN_VALIDATION"),
        ("IN_VALIDATION", "VALIDATED_PASS"),
    ]


def bumped(by: float) -> dict[str, Callable[[float], float]]:
    """submit_eval edits: two of the developer's numbers off by `by`."""
    return {"models.champion.brier": lambda b: b + by, "models.rules_only.pr_auc": lambda p: p + by}


def test_mismatches_and_a_changed_dataset_open_high_findings_but_do_not_fail(  # D7
    settings: Settings, session: Session, s3: Any, submit_eval: SubmitEval, stub_suite: StubSuite
) -> None:
    stub_suite()
    submitted = submit_eval(bumped(1e-5))
    submitted.dataset_sha256 = "0" * 64
    session.commit()
    run = validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert run.result is RunResult.PASS and submitted.status is Status.VALIDATED_PASS
    mismatch, dataset = open_findings(session)
    assert mismatch.severity is dataset.severity is Severity.HIGH
    assert "champion.brier" in mismatch.detail and "rules_only.pr_auc" in mismatch.detail
    assert not mismatch.detail.startswith("eval.json changed")
    assert "0" * 64 in dataset.detail
    assert run.summary is not None and len(run.summary["mismatches"]) == 2
    assert run.summary["dataset_matches"] is False


def test_an_eval_json_changed_after_submit_says_so_in_its_finding(  # M3
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion, stub_suite: StubSuite
) -> None:
    stub_suite()
    changed = b'{"models": {}}'
    s3.put_object(Bucket="railguard", Key="models/fraud_gbm/1/eval.json", Body=changed)
    stored = submitted_sha256(session, submitted)["eval.json"]
    validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    [mismatch] = open_findings(session)
    assert mismatch.severity is Severity.HIGH
    assert mismatch.detail.startswith(
        f"eval.json changed after submit: sha256 {stored} vs {hashlib.sha256(changed).hexdigest()}"
    )


def test_the_recompute_tolerance_comes_from_the_thresholds(
    settings: Settings, session: Session, s3: Any, submit_eval: SubmitEval, stub_suite: StubSuite
) -> None:
    stub_suite()
    submit_eval(bumped(1e-5))
    loose = load_thresholds() | {"recompute_tolerance": 1e-4}
    run = validate(
        session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR, thresholds=loose
    )
    assert run.summary is not None and run.summary["mismatches"] == []
    assert open_findings(session) == []


def test_the_real_suite_fails_the_small_model(  # Ruling R9: the suite's own verdict
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion
) -> None:
    run = validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert run.result is RunResult.FAIL and submitted.status is Status.VALIDATED_FAIL
    results = {
        r.test_id: r for r in session.scalars(select(TestResult).where(TestResult.run_id == run.id))
    }
    assert len(results) == 22
    failed = sorted(t for t, r in results.items() if r.status is TestStatus.FAIL)
    warned = sorted(t for t, r in results.items() if r.status is TestStatus.WARN)
    assert {"DATA-001", "CAL-001"} <= set(failed)
    found = open_findings(session)
    assert sorted(f.title.split()[0] for f in found if f.severity is Severity.HIGH) == failed
    assert sorted(f.title.split()[0] for f in found if f.severity is Severity.MEDIUM) == warned
    html = report_of(s3, run)
    assert html.count('<img alt="') == 6
    agreement = results["EXPL-002"].value
    assert agreement is not None and f"{agreement:.1%}" in html


def test_the_pdf_is_stored_when_weasyprint_renders(
    settings: Settings,
    session: Session,
    s3: Any,
    submitted: ModelVersion,
    stub_suite: StubSuite,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_suite()
    monkeypatch.setattr(validate_module, "render_pdf", render_pdf)  # undo the conftest stub
    pdf = b"%PDF-1.7 fake"
    fake = SimpleNamespace(HTML=lambda string: SimpleNamespace(write_pdf=lambda: pdf))
    monkeypatch.setitem(sys.modules, "weasyprint", fake)
    run = validate(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert run.summary is not None
    assert run.summary["report_pdf_sha256"] == hashlib.sha256(pdf).hexdigest()
    key = f"reports/fraud_gbm/1/run-{run.id}/report.pdf"
    assert get_verified(s3, "railguard", key, run.summary["report_pdf_sha256"]) == pdf
    assert (settings.rg_reports_dir / f"fraud_gbm/1/run-{run.id}/report.pdf").read_bytes() == pdf
