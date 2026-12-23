"""The validation report (spec 10.7; M5 plan D11). build_context gathers every value and chart as
plain JSON, which validate stores as context.json; render_html renders it, before the decision
and again with it. Jinja's autoescape is on, so text people typed is never markup."""

import contextlib
import io
import json
import logging
import platform
from collections.abc import Iterable, Mapping, Sequence
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

import jinja2
import polars as pl

from rg_common.inventory import Finding, Model, ModelVersion, TestStatus, ValidationRun
from rg_credit.dataset import TEST_YEARS, TRAIN_YEARS, VALID_YEARS, date_of
from rg_credit.run import BANNER as CREDIT_BANNER
from rg_credit.run import REFERRAL_RATE, dataset_facts, hide_small, kind_of
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.evaluate import BANNER
from rg_train.export import onnx_probability
from rg_wb.evidence import Evidence
from rg_wb.metrics import COMPARED
from rg_wb.report.charts import charts
from rg_wb.report.honesty import honesty_numbers
from rg_wb.suite import Outcome, catalogue

TEMPLATE = jinja2.Environment(autoescape=True, undefined=jinja2.StrictUndefined).from_string(
    (Path(__file__).parent / "templates" / "report.html.j2").read_text()
)
LIBRARIES = ("numpy", "polars", "scikit-learn", "onnxruntime", "shap", "matplotlib", "jinja2",
             "weasyprint")  # fmt: skip


def jsonable(value: Any) -> Any:
    """value as plain JSON values: numpy numbers as Python ones, keys as strings, and NaN and the
    infinities as None, because Postgres jsonb refuses them."""
    text = json.dumps(value, default=lambda v: v.tolist())  # numpy scalars and arrays
    return json.loads(text, parse_constant=lambda _: None)


def build_context(
    evidence: Evidence,
    outcomes: Mapping[str, Outcome],
    run: ValidationRun,
    version: ModelVersion,
    model: Model,
    findings: Sequence[Finding],
) -> dict[str, Any]:
    ev, meta = evidence, evidence.artifacts.meta
    splits = ev.dataset.frame.group_by("split").agg(rows=pl.len(), fraud=pl.col("is_fraud").sum())
    volumes = {row["split"]: row for row in splits.to_dicts()}
    titles = catalogue(ev.domain)
    context = {
        "domain": ev.domain,
        "banner": CREDIT_BANNER if ev.domain == "credit" else BANNER,
        "model": {"name": model.name, "purpose": model.purpose, "tier": model.risk_tier,
                  "materiality": model.materiality.value, "complexity": model.complexity.value},
        "version": {"number": version.version, "developer": version.developer,
                    "git_commit": version.git_commit, "artifact_sha256": version.artifact_sha256,
                    "dataset_sha256": version.dataset_sha256},
        "run": {"id": run.id, "validator": run.validator, "suite_version": run.suite_version,
                "started_at": run.started_at.isoformat(timespec="minutes"),
                "result": run.result.value if run.result else None},
        "meta": {key: meta.get(key) for key in (
            "run_id", "label_as_of_day", "maturity_days", "feature_names", "hyperparameters",
            "t_hold", "t_block", "sklearn_sha256", "onnx_opset", "library_versions")},
        "data": {
            "splits": [
                {"name": s, "days": meta.get(f"{s}_days")}
                | volumes.get(s, {"rows": 0, "fraud": 0})
                for s in ("train", "valid", "test")
            ],
            "warmup_days": ev.dataset.splits.warmup_days,
            "rebuilt_sha256": ev.dataset_sha256,
            "matches": ev.dataset_matches,
        },
        "metrics": {name: {p: m.get(p) for p in COMPARED} for name, m in ev.recomputed.items()},
        "mismatches": ev.mismatches,
        "tolerance": ev.tolerance,
        "tests": [
            {"id": t, "title": titles[t], "status": o.status.value, "value": o.value,
             "threshold": o.threshold, "reason": o.details.get("reason")}
            for t, o in outcomes.items()
        ],
        "counts": {s.value: sum(o.status is s for o in outcomes.values()) for s in TestStatus},
        "expl_002": outcomes["EXPL-002"].value,
        "expl_002_details": outcomes["EXPL-002"].details,
        "findings": findings_json(findings),
        "charts": charts(ev, outcomes),
        "libraries": {"python": platform.python_version()}
        | {name: package_version(name) for name in LIBRARIES},
    }  # fmt: skip
    if ev.domain == "credit":
        context["credit"] = _credit_facts(ev)
    else:
        context["honesty"] = honesty_numbers(ev)
    return dict(jsonable(context))


def _credit_facts(ev: Evidence) -> dict[str, Any]:
    """What a loan report says that a payments one doesn't, worked out here rather than read from
    the developer's meta. Counts under 10 are hidden."""
    meta = ev.artifacts.meta
    facts = dataset_facts(ev.dataset, kind_of(ev.artifacts.model))
    valid = onnx_probability(ev.artifacts.onnx, ev.dataset.matrix("valid")[0])
    referred = calibrate(valid, CalibrationTable(**meta["calibration"])) >= meta["t_hold"]
    years = json.loads((ev.run_dir / "manifest.json").read_text())["years"]
    used = (TRAIN_YEARS, VALID_YEARS, TEST_YEARS)
    unknown = sum(years[str(y)]["unknown"] for first, last in used for y in range(first, last + 1))
    return {
        "role": facts["role"],
        "kind": facts["kind"],
        "release": facts["data_release"],
        "as_of": date_of(facts["label_as_of_day"]).isoformat(),
        "maturity_days": facts["maturity_days"],
        "quarters": facts["test_block_count"],
        "referral_limit": REFERRAL_RATE,
        "referred_in_calibration": float(referred.mean()),
        "unknown": hide_small(unknown),
        "years": {"train": TRAIN_YEARS, "valid": VALID_YEARS, "test": TEST_YEARS},
    }


def findings_json(findings: Iterable[Finding]) -> list[dict[str, Any]]:
    """The report's findings table: each finding's status and, once closed, its resolution. The
    decision re-render replaces context.json's copy with the findings as they are then."""
    return [
        {"id": f.id, "severity": f.severity.value, "status": f.status.value, "title": f.title,
         "detail": f.detail, "resolution": f.resolution}
        for f in findings
    ]  # fmt: skip


def render_html(context: dict[str, Any], decision: dict[str, Any] | None = None) -> str:
    """The report. decision, once there is one, fills the sign-off and conditions: its keys are
    decision (APPROVE or REJECT), approver, decided_at and conditions."""
    # A context stored before the credit model has no domain.
    return TEMPLATE.render(c={"domain": "payments"} | context, decision=decision)


def render_pdf(html: str) -> bytes | None:
    """The report as PDF, or None when WeasyPrint or its system libraries (Pango) won't load or
    the render fails; the report is then HTML only (spec 16.1)."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # it prints install help when they don't
            import weasyprint
    except (ImportError, OSError):
        return None
    try:
        pdf: bytes = weasyprint.HTML(string=html).write_pdf()
    except Exception:  # a PDF is optional; never let it stop a validation
        logging.getLogger(__name__).warning("PDF render failed; HTML only", exc_info=True)
        return None
    return pdf
