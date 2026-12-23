import hashlib
import json
import sys
import webbrowser
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import Result

from rg_common.inventory import (
    Finding,
    FindingSource,
    FindingStatus,
    Level,
    Model,
    ModelVersion,
    RunResult,
    Severity,
    TestStatus,
    ValidationRun,
)
from rg_common.objectstore import parse_s3_uri
from rg_common.settings import Settings
from rg_wb import cli as cli_module
from rg_wb.evidence import Evidence
from rg_wb.report.render import build_context, render_html, render_pdf
from rg_wb.suite import CATALOGUE_ORDER, Outcome

BANNER = "Synthetic data. Portfolio project. Not a real bank model."
NOTE = "ground truth: information a real bank would not have"
Context = Callable[..., dict[str, Any]]


@pytest.fixture
def minimal_context(small_evidence: Evidence) -> Context:
    """build_context on the small model with every test passing but EXPL-002, read back from JSON
    the way the decision re-render reads context.json (D11)."""

    def make(
        finding_title: str = "CAL-001 FAIL: Calibration slope and intercept",
    ) -> dict[str, Any]:
        outcomes = {t: Outcome(TestStatus.PASS, 0.0, "stub") for t in CATALOGUE_ORDER} | {
            "EXPL-002": Outcome(TestStatus.WARN, 0.1389, "WARN below 0.6")
        }
        model = Model(
            name="fraud_gbm",
            purpose="Hold & block <fraud>",
            owner="anirud.dev",
            materiality=Level.HIGH,
            complexity=Level.HIGH,
            risk_tier=1,
        )
        meta = small_evidence.artifacts.meta
        version = ModelVersion(
            version=1,
            developer="anirud.dev",
            git_commit="abc1234",
            artifact_sha256=meta["onnx_sha256"],
            dataset_sha256=meta["dataset_sha256"],
            meta=meta,
        )
        run = ValidationRun(
            id=7,
            validator="anirud.validator",
            suite_version="1",
            started_at=datetime(2026, 12, 4, tzinfo=UTC),
            result=RunResult.PASS,
        )
        finding = Finding(
            id=3,
            severity=Severity.MEDIUM,
            title=finding_title,
            detail="d",
            status=FindingStatus.OPEN,
            source=FindingSource.VALIDATION,
        )
        context = build_context(small_evidence, outcomes, run, version, model, [finding])
        return dict(json.loads(json.dumps(context, allow_nan=False)))

    return make


def test_report_escapes_user_text(minimal_context: Context) -> None:  # Review Focus 5
    decision = {"decision": "APPROVE", "approver": "anirud.validator",
                "decided_at": "2026-12-05", "conditions": 'a & "b"'}  # fmt: skip
    html = render_html(minimal_context(finding_title="<script>x</script>"), decision)
    assert "<script>x" not in html and "&lt;script&gt;x&lt;/script&gt;" in html
    assert "a &amp; &#34;b&#34;" in html
    assert "Hold &amp; block &lt;fraud&gt;" in html


def test_report_says_what_it_does_not_hold(minimal_context: Context) -> None:
    html = render_html(minimal_context())
    assert "validation_runs" in html and NOTE in html
    assert BANNER in html and "E-23 compliant" not in html
    assert "modelled on OSFI E-23's expectations" in html
    # Limitations: the measured reason-code agreement and the limit on ADR-018's partition mismatch.
    assert "13.9%" in html and "under 0.1% had an online feature" in html


def test_the_reason_code_limitation_gives_the_overlap_and_the_easy_answer(
    minimal_context: Context,
) -> None:
    context = minimal_context() | {
        "expl_002": 0.98,
        "expl_002_details": {
            "overlap": 0.865, "commonest_code": "QUIET_PAYEE", "commonest_code_agreement": 0.997,
        },
    }  # fmt: skip
    html = render_html(context)
    assert "98.0% of a payment" in html and "overlap by 86.5%" in html
    assert "every payment QUIET_PAYEE alone would score 99.7%" in html
    unmeasured = render_html(context | {"expl_002": None, "expl_002_details": {"reason": "x"}})
    assert "This run didn't measure how closely" in unmeasured and "n/a of" not in unmeasured


def test_sign_off_shows_the_decision_or_that_there_is_none(minimal_context: Context) -> None:
    context = minimal_context()
    pending = render_html(context)
    assert "No decision recorded yet" in pending
    decision = {"decision": "REJECT", "approver": "anirud.validator",
                "decided_at": "2026-12-05", "conditions": "Recalibrate first"}  # fmt: skip
    signed = render_html(context, decision)
    assert "No decision recorded yet" not in signed
    assert all(v in signed for v in decision.values())


def test_a_rejection_shows_its_reason_as_one(minimal_context: Context) -> None:
    decision = {"decision": "REJECT", "approver": "anirud.validator",
                "decided_at": "2026-12-05", "conditions": "Recalibrate first"}  # fmt: skip
    rejected = render_html(minimal_context(), decision)
    assert "<h2>Conditions of approval</h2>" in rejected
    assert "Reason for rejection: Recalibrate first" in rejected
    approved = render_html(minimal_context(), decision | {"decision": "APPROVE"})
    assert "Reason for rejection" not in approved and "<p>Recalibrate first</p>" in approved


def test_pdf_is_skipped_without_system_libraries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "weasyprint", None)  # import raises ImportError
    assert render_pdf("<html></html>") is None


def test_a_failing_pdf_render_leaves_the_report_html_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:  # spec 16.1
    def broken() -> NoReturn:
        raise RuntimeError("no fonts")

    fake = SimpleNamespace(HTML=lambda string: SimpleNamespace(write_pdf=broken))
    monkeypatch.setitem(sys.modules, "weasyprint", fake)
    assert render_pdf("<html></html>") is None
    assert "no fonts" in caplog.text


def test_validate_and_report_open_from_the_cli(
    cli: Callable[..., Result],
    settings: Settings,
    session: Session,
    s3: Any,
    submitted: ModelVersion,
    stub_suite: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_suite()
    monkeypatch.setattr(cli_module, "s3_client", lambda _: s3)
    monkeypatch.setenv("RG_RUNS_DIR", str(settings.rg_runs_dir))
    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", opened.append)

    r = cli("--as", "anirud.dev", "validate", "fraud_gbm", "1")
    assert r.exit_code == 1 and "spec 10.1" in r.stderr
    r = cli("--as", "anirud.validator", "validate", "fraud_gbm", "1")
    assert r.exit_code == 0, r.output
    assert BANNER in r.stdout and "DATA-001" in r.stdout and "result: PASS" in r.stdout

    r = cli("report", "open", "fraud_gbm", "1")
    assert r.exit_code == 0, r.output
    run = session.scalars(select(ValidationRun)).one()
    [uri] = opened
    local = Path(uri.removeprefix("file://"))
    assert hashlib.sha256(local.read_bytes()).hexdigest() == run.report_sha256

    s3.put_object(Bucket="railguard", Key=parse_s3_uri(run.report_uri or "")[1], Body=b"changed")
    r = cli("report", "open", "fraud_gbm", "1")
    assert r.exit_code == 1 and "does not match" in r.stderr and len(opened) == 1
