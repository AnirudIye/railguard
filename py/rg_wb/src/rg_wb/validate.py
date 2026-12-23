"""rg-wb validate (spec 10.5 to 10.7; M5 plan D3, D4, D7, D10, D11): gather the evidence, run the
suite, then record the results, the findings, the report and the verdict.

The move to IN_VALIDATION commits, then the run row commits, so a crash after either leaves a
version that validate takes up again (D3), or that a validator rejects if no run can finish.
Everything the run decides commits together at the end, or none of it does: then only the audit row
validation.error does."""

import json
import time
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from rg_common.inventory import (
    Finding,
    Model,
    ModelVersion,
    RunResult,
    Severity,
    Status,
    TestResult,
    TestStatus,
    ValidationRun,
    audit,
    transition,
)
from rg_common.objectstore import put_bytes, s3_uri
from rg_common.settings import Settings
from rg_wb.actions import ActionError, find_version, open_finding
from rg_wb.evidence import Evidence, gather, submitted_sha256
from rg_wb.identity import refuse_developer
from rg_wb.metrics import COMPARED
from rg_wb.report.render import build_context, jsonable, render_html, render_pdf
from rg_wb.suite import SUITE_VERSION, Outcome, catalogue, load_thresholds, run_suite

SEVERITY = {TestStatus.FAIL: Severity.HIGH, TestStatus.WARN: Severity.MEDIUM}  # D10
DETAIL = (
    600  # characters of a test's details quoted in its finding, or of an error in the audit log
)


def validate(
    session: Session,
    client: Any,
    settings: Settings,
    *,
    name: str,
    version: int,
    actor: str,
    thresholds: Mapping[str, Any] | None = None,
) -> ValidationRun:
    model, mv = find_version(session, name, version, lock=True)
    refuse_developer(actor, mv.developer, "validate")  # D4
    # IN_VALIDATION: a crashed run's, taken up (D3)
    if mv.status not in (Status.SUBMITTED, Status.IN_VALIDATION):
        raise ActionError(
            f"{name} v{version} is {mv.status.value}; only a SUBMITTED version, or one a crashed "
            "run left IN_VALIDATION, can be validated"
        )
    if mv.status is Status.SUBMITTED:
        transition(session, mv, Status.IN_VALIDATION, actor=actor)
        session.commit()
    run = ValidationRun(
        version_id=mv.id, validator=actor, suite_version=SUITE_VERSION, started_at=datetime.now(UTC)
    )
    session.add(run)
    session.flush()
    audit(session, actor=actor, action="validation.start", entity="validation_run",
          entity_id=run.id, payload={"model": name, "version": version})  # fmt: skip
    session.commit()

    clock = time.perf_counter()
    try:
        run_dir = settings.rg_runs_dir / mv.meta["run_id"]
        if not run_dir.is_dir():
            raise ActionError(
                f"{name} v{version} was trained on the run {mv.meta['run_id']!r}, but "
                f"{run_dir} doesn't exist; set RG_RUNS_DIR to the folder that holds it"
            )
        thresholds = load_thresholds() if thresholds is None else thresholds
        evidence = gather(
            mv, client, settings, submitted=submitted_sha256(session, mv),
            tolerance=thresholds["recompute_tolerance"],
        )  # fmt: skip
        seconds = {"gather": time.perf_counter() - clock}
        outcomes = run_suite(evidence, model.risk_tier, thresholds)
        seconds["suite"] = time.perf_counter() - clock - seconds["gather"]
        session.commit()  # Postgres stamps a row with its transaction's start, minutes ago by now
        find_version(session, name, version, lock=True)  # reads mv again
        if mv.status is not Status.IN_VALIDATION:
            raise ActionError(
                f"{name} v{version} became {mv.status.value} while run {run.id} was working, so "
                "this run records nothing"
            )
        _record(session, client, settings, actor, model, mv, run, evidence, outcomes, seconds)
        session.commit()
    except BaseException as e:
        session.rollback()
        error = f"{type(e).__name__}: {e}"[:DETAIL]
        audit(session, actor=actor, action="validation.error", entity="validation_run",
              entity_id=run.id,
              payload={"model": name, "version": version, "error": error})  # fmt: skip
        session.commit()
        raise
    return run


def _record(
    session: Session,
    client: Any,
    settings: Settings,
    actor: str,
    model: Model,
    mv: ModelVersion,
    run: ValidationRun,
    ev: Evidence,
    outcomes: Mapping[str, Outcome],
    seconds: dict[str, float],
) -> None:
    """Step 4, uncommitted: results, findings, report, then the transition, audited last."""
    clock = time.perf_counter()
    for test_id, o in outcomes.items():
        session.add(TestResult(run_id=run.id, test_id=test_id, status=o.status, value=o.value,
                               threshold=o.threshold, details=jsonable(o.details)))  # fmt: skip

    def finding(severity: Severity, title: str, detail: str) -> None:
        open_finding(session, actor=actor, model=model, version=mv.version, severity=severity,
                     title=title, detail=detail)  # fmt: skip

    titles = catalogue(ev.domain)
    for test_id, o in outcomes.items():
        if o.status in SEVERITY:  # D10
            value = "none" if o.value is None else f"{o.value:.6g}"
            details = json.dumps(jsonable(o.details))
            finding(
                SEVERITY[o.status],
                f"{test_id} {o.status.value}: {titles[test_id]}",
                f"Value {value}; threshold: {o.threshold}. Details, in full in run {run.id}'s "
                f"test_results: {details if len(details) <= DETAIL else details[:DETAIL] + ' ...'}",
            )
    if ev.mismatches:  # D7
        changed = ev.artifacts.eval_changed
        finding(
            Severity.HIGH,
            "Recomputed metrics differ from the developer's eval.json",
            (f"{changed}, so it was read as empty. " if changed else "")
            + f"{len(ev.mismatches)} numbers differ by more than {ev.tolerance} "
            "(developer's vs the workbench's): " + "; ".join(ev.mismatches),
        )
    if ev.meta_mismatches:
        finding(
            Severity.HIGH,
            "model_meta.json disagrees with the rebuilt dataset or the model",
            "Submitted vs the workbench's: " + "; ".join(ev.meta_mismatches),
        )
    if not ev.dataset_matches:  # D7
        finding(
            Severity.HIGH,
            "The rebuilt dataset's sha256 differs from the submitted one",
            f"Rebuilt {ev.dataset_sha256}; inventory {mv.dataset_sha256}; "
            f"model_meta.json {ev.artifacts.meta.get('dataset_sha256')}",
        )

    failed = any(o.status is TestStatus.FAIL for o in outcomes.values())
    run.result = result = RunResult.FAIL if failed else RunResult.PASS
    run.finished_at = datetime.now(UTC)
    findings = session.scalars(
        select(Finding).where(Finding.version_id == mv.id).order_by(Finding.id)
    )
    context = build_context(ev, outcomes, run, mv, model, list(findings))
    html = render_html(context)
    pdf = render_pdf(html)
    files = {"report.html": html.encode(), "context.json": json.dumps(context).encode()}
    if pdf is not None:
        files["report.pdf"] = pdf
    folder = f"{model.name}/{mv.version}/run-{run.id}"
    hashes = {}
    for file, data in files.items():
        hashes[file] = put_bytes(client, settings.s3_bucket, f"reports/{folder}/{file}", data)
        local = settings.rg_reports_dir / folder / file
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(data)
    run.report_uri = s3_uri(settings.s3_bucket, f"reports/{folder}/report.html")
    run.report_sha256 = hashes["report.html"]
    seconds["record"] = time.perf_counter() - clock
    run.summary = jsonable(
        {
            "counts": Counter(o.status.value for o in outcomes.values()),
            "metrics": {m: {p: v.get(p) for p in COMPARED} for m, v in ev.recomputed.items()},
            "mismatches": ev.mismatches,
            "dataset_sha256": ev.dataset_sha256,
            "dataset_matches": ev.dataset_matches,
            "seconds": seconds,
            "context_sha256": hashes["context.json"],  # D11: the decision re-render checks it
        }
        | ({"report_pdf_sha256": hashes["report.pdf"]} if pdf is not None else {})
    )
    transition(
        session,
        mv,
        Status.VALIDATED_FAIL if failed else Status.VALIDATED_PASS,
        actor=actor,
        payload={"run_id": run.id, "result": result.value, "report_sha256": run.report_sha256},
    )
