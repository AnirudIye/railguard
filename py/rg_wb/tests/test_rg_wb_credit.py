"""The credit default model in the workbench (ADR-016), on generated loans."""

import json
import re
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from typer.testing import Result

from rg_common.inventory import (
    DeploymentMode,
    Finding,
    Level,
    LifecycleEvent,
    Model,
    ModelVersion,
    RunResult,
    Status,
    TestResult,
    TestStatus,
    ValidationRun,
)
from rg_common.settings import Settings
from rg_train.submit import submit
from rg_wb import actions
from rg_wb import cli as cli_module
from rg_wb.evidence import Evidence, gather, submitted_sha256
from rg_wb.report.render import render_html
from rg_wb.suite import CATALOGUE_ORDER, TESTS, load_thresholds
from rg_wb.validate import validate

SubmitCredit = Callable[..., ModelVersion]


@pytest.fixture
def credit_settings(settings: Settings, credit_run: Path) -> Settings:
    return settings.model_copy(update={"rg_runs_dir": credit_run.parent})


@pytest.fixture
def submit_credit(
    session: Session, s3: Any, credit_artifacts: dict[str, Path], tmp_path: Path
) -> SubmitCredit:
    """Registers credit_default at Tier 2 and submits one kind, optionally with an edited eval."""

    def _submit(kind: str, edit_eval: Callable[[dict[str, Any]], None] | None = None) -> Any:
        if not session.query(Model).filter_by(name="credit_default").first():
            session.add(Model(name="credit_default", purpose="test", owner="anirud.dev",
                              materiality=Level.MEDIUM, complexity=Level.MEDIUM,
                              risk_tier=2))  # fmt: skip
        folder = shutil.copytree(credit_artifacts[kind], tmp_path / kind)
        if edit_eval:
            body = json.loads((folder / "eval.json").read_text())
            edit_eval(body)
            (folder / "eval.json").write_text(json.dumps(body))
        version = submit(folder, session, s3, "railguard", developer="anirud.dev")
        session.commit()
        return version

    return _submit


def gathered(version: ModelVersion, session: Session, s3: Any, settings: Settings) -> Evidence:
    return gather(
        version, s3, settings, eval_sha256=submitted_sha256(session, version)["eval.json"],
        tolerance=load_thresholds()["recompute_tolerance"],
    )  # fmt: skip


@pytest.mark.parametrize("kind", ["scorecard", "gbm"])
def test_gather_recomputes_credit_numbers(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit, kind: str
) -> None:
    ev = gathered(submit_credit(kind), session, s3, credit_settings)
    assert ev.domain == "credit"
    assert ev.dataset_matches and ev.mismatches == []
    assert set(ev.recomputed) == {"champion", "logistic_regression", "rules_only"}


def test_an_edited_eval_is_a_mismatch(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit
) -> None:
    def edit(body: dict[str, Any]) -> None:
        body["models"]["champion"]["pr_auc"] += 0.01

    ev = gathered(submit_credit("scorecard", edit), session, s3, credit_settings)
    assert [m.split(":")[0] for m in ev.mismatches] == ["champion.pr_auc"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("label_as_of_day", 36_000), ("maturity_days", 5000), ("test_block_count", 400),
     ("role", "challenger"), ("test_days", [1, 2])],
)  # fmt: skip
def test_a_false_meta_field_opens_a_high_finding(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit,
    stub_suite: Callable[..., None], field: str, value: Any,
) -> None:  # fmt: skip
    stub_suite()
    version = submit_credit("scorecard")
    version.meta = version.meta | {field: value}
    session.commit()
    run = validate(session, s3, credit_settings, name="credit_default", version=version.version,
                   actor="anirud.validator")  # fmt: skip
    found = session.scalars(select(Finding).where(Finding.severity == "HIGH")).one()
    assert "model_meta.json" in found.title and field in found.detail
    html = report_of(version, run, credit_settings)
    assert "2026-06-30" in html and "8 origination quarters" in html
    assert "<td>champion</td>" in html and "549 days" in html


def test_an_unknown_domain_raises(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit
) -> None:
    version = submit_credit("scorecard")
    version.meta = version.meta | {"domain": "weather"}
    session.commit()
    with pytest.raises(ValueError, match="weather"):
        gathered(version, session, s3, credit_settings)


def test_gather_without_domain_is_payments(small_evidence: Evidence) -> None:
    assert "domain" not in small_evidence.artifacts.meta
    assert small_evidence.domain == "payments"
    assert small_evidence.dataset_matches and small_evidence.mismatches == []


PAYMENT_WORDS = ("synthetic", "fraud", "payment", "uetr", "sim day", "sim-day", "simulat")
GOLDEN = Path(__file__).with_name("golden")


def payment_words(text: str) -> list[str]:
    text = re.sub(r"base64,[^\"]+", "", text).lower()
    return [w for w in PAYMENT_WORDS if w in text]


@pytest.fixture
def run_credit(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit
) -> Callable[..., tuple[ModelVersion, ValidationRun]]:
    """Submits one kind and validates it for real; the scorer command would fail if started."""
    settings = credit_settings.model_copy(update={"rg_scorer_cmd": "/usr/bin/false"})

    def _run(kind: str, **kwargs: Any) -> tuple[ModelVersion, ValidationRun]:
        version = submit_credit(kind)
        run = validate(session, s3, settings, name="credit_default", version=version.version,
                       actor="anirud.validator", **kwargs)  # fmt: skip
        return version, run

    return _run


def report_of(version: ModelVersion, run: ValidationRun, settings: Settings) -> str:
    folder = settings.rg_reports_dir / f"credit_default/{version.version}/run-{run.id}"
    return (folder / "report.html").read_text()


def results(session: Session, run: ValidationRun) -> dict[str, TestResult]:
    rows = session.scalars(select(TestResult).where(TestResult.run_id == run.id))
    return {r.test_id: r for r in rows}


def test_tier_2_skips_rob_and_ops_and_batch_only_tests_say_why(
    session: Session, run_credit: Any
) -> None:
    _, run = run_credit("scorecard")
    rows = results(session, run)
    assert list(rows) == CATALOGUE_ORDER
    skipped = {t: r.details or {} for t, r in rows.items() if r.status is TestStatus.NA}
    reasons = {t: details.get("reason") for t, details in skipped.items()}
    by_tier = {t for t, reason in reasons.items() if reason == "not required at Tier 2"}
    assert by_tier == {"ROB-001", "ROB-002", "OPS-001"}
    batch = {t for t, reason in reasons.items() if reason == "batch only: no Java scorer"}
    assert batch == {"PAR-002", "EXPL-002"}
    assert "protected characteristics" in (reasons["FAIR-001"] or "")


@pytest.mark.parametrize("kind", ["scorecard", "gbm"])
def test_credit_report_reads_as_a_loan_report(
    session: Session, credit_settings: Settings, run_credit: Any, kind: str
) -> None:
    version, run = run_credit(kind)
    html = report_of(version, run, credit_settings)
    payments = (GOLDEN / "payments_report.html").read_text()
    headings = re.findall(r"<h2>(.*?)</h2>", html)
    assert len(headings) == 11 and headings == re.findall(r"<h2>(.*?)</h2>", payments)
    findings = session.scalars(select(Finding).where(Finding.version_id == version.id)).all()
    assert payment_words(html + "".join(f.title + f.detail for f in findings)) == []
    assert "Freddie Mac loan data" in html and "8 origination quarters" in html
    role = {"scorecard": "champion", "gbm": "challenger"}[kind]
    assert f"<td>{role}</td>" in html
    assert "at most 5% of the 2021 and 2022 loans" in html
    assert "credit score below 660, LTV above 95 or debt-to-income above 45" in html
    assert "isn't known on the day a loan is made" in html
    if kind == "gbm":
        assert "champion" not in re.sub(r"base64,[^\"]+", "", html)


def test_quarterly_recall_is_keyed_by_quarter(session: Session, run_credit: Any) -> None:
    _, run = run_credit("scorecard")
    details = results(session, run)["PERF-004"].details or {}
    assert list(details["quarterly_recall"])[0] == "2023 Q1" and "daily_recall" not in details


def test_performance_column_fails_data_005(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit
) -> None:
    ev = gathered(submit_credit("scorecard"), session, s3, credit_settings)
    assert TESTS["DATA-005"].run(ev, {}).status is TestStatus.PASS
    leaky = replace(ev.dataset, frame=ev.dataset.frame.with_columns(zero_balance_code=pl.lit("")))
    out = TESTS["DATA-005"].run(replace(ev, dataset=leaky), {})
    assert out.status is TestStatus.FAIL and out.details["columns"] == ["zero_balance_code"]


def test_a_failing_credit_version_still_gets_a_report(
    credit_settings: Settings, run_credit: Any
) -> None:
    strict = load_thresholds() | {"CAL-001": {"slope": [5, 6], "intercept_abs_max": 0.5}}
    version, run = run_credit("scorecard", thresholds=strict)
    assert run.result is RunResult.FAIL and version.status is Status.VALIDATED_FAIL
    assert "do not approve. CAL-001" in report_of(version, run, credit_settings)


def test_old_context_without_domain_renders_the_same() -> None:
    context = json.loads((GOLDEN / "payments_context.json").read_text())
    decision = {"decision": "APPROVE", "approver": "anirud.validator",
                "decided_at": "2026-12-05", "conditions": "Daily monitoring"}  # fmt: skip
    assert render_html(context) == (GOLDEN / "payments_report.html").read_text()
    signed = (GOLDEN / "payments_report_signed.html").read_text()
    assert render_html(context, decision) == signed


@pytest.mark.parametrize("mode", list(DeploymentMode))
def test_promote_refuses_a_batch_model(
    session: Session, submit_credit: SubmitCredit, mode: DeploymentMode
) -> None:
    version = submit_credit("scorecard")
    version.status = Status.APPROVED
    session.commit()
    with pytest.raises(actions.ActionError, match="batch model; it is never deployed"):
        actions.promote(session, name="credit_default", version=version.version,
                        actor="anirud.validator", mode=mode)  # fmt: skip
    actions.retire(session, name="credit_default", version=version.version,
                   actor="anirud.validator")  # fmt: skip
    assert session.scalar(select(func.count()).select_from(LifecycleEvent)) == 0


def test_the_cli_validates_approves_and_lists_a_batch_model(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit,
    stub_suite: Callable[..., None], registered: Model, cli: Callable[..., Result],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    version = submit_credit("scorecard").version
    monkeypatch.setattr(cli_module, "s3_client", lambda _: s3)
    monkeypatch.setenv("RG_RUNS_DIR", str(credit_settings.rg_runs_dir))
    monkeypatch.setenv("RG_IDENTITY", "anirud.validator")
    stub_suite()
    shown = cli("--as", "anirud.validator", "validate", "credit_default", str(version))
    assert shown.exit_code == 0, shown.output
    assert "Freddie Mac loan data" in shown.output and payment_words(shown.output) == []
    assert "result: PASS" in shown.output
    ok = cli("--as", "anirud.validator", "approve", "credit_default", str(version),
             "--conditions", "Weekly monitoring")  # fmt: skip
    assert ok.exit_code == 0, ok.output
    assert "revalidate by 2026-12-27" in ok.output and payment_words(ok.output) == []
    due = cli("due", "--as-of-day", "99999")
    assert "nothing due" in due.output
    listed = cli("model", "list").output.splitlines()
    assert [line.split()[:3] for line in listed] == [
        ["credit_default", "Tier", "2"], ["fraud_gbm", "Tier", "1"],
    ]  # fmt: skip
    assert "MEDIUM" in listed[0] and listed[0].endswith("1 version")
    assert listed[1].endswith("0 versions")
