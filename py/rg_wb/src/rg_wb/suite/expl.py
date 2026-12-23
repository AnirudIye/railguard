"""EXPL-001 and EXPL-002 (spec 9.5, 10.6; plan D5, D9; ADR-017): exact SHAP values from the saved
scikit-learn model, as global importance and as the yardstick for the scorer's own reason codes."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl
import shap

from rg_common.inventory import TestStatus
from rg_train.codes import top_codes
from rg_wb import scorer_jar
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test
from rg_wb.suite.rob import sample


def _shap(model: Any, x: npt.NDArray[np.float32]) -> npt.NDArray[np.float64]:
    """SHAP values in raw log-odds, one row per payment or loan, one column per feature: the
    model's own when it has them (the scorecard's are exact), else TreeSHAP."""
    if hasattr(model, "shap_values"):
        return np.asarray(model.shap_values(x), dtype=np.float64)
    return np.asarray(shap.TreeExplainer(model).shap_values(x), dtype=np.float64)


@suite_test("EXPL-001")
def expl_001(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    """Mean |SHAP| per feature on seeded test rows; the value is the top feature's share."""
    cfg = thresholds["EXPL-001"]
    threshold = "always produced"
    x, _ = ev.dataset.matrix("test")
    rows = sample(len(x), cfg["rows"], cfg["seed"])
    mean_abs = np.abs(_shap(ev.artifacts.model, x[rows])).mean(axis=0) if rows.size else None
    if mean_abs is None or not mean_abs.sum() > 0:  # nothing to chart is never a pass
        return Outcome(TestStatus.FAIL, None, threshold, {"reason": "no SHAP importance"})
    importance = dict(zip(ev.dataset.spec.names, mean_abs.tolist(), strict=True))
    value = float(mean_abs.max() / mean_abs.sum())
    return Outcome(TestStatus.PASS, value, threshold, {"importance": importance, "rows": rows.size})


def agreement(r: Sequence[Sequence[str]], s: Sequence[Sequence[str]]) -> float:
    """The mean over payments of |R ∩ S| / |R|; a payment with no reason codes scores 0."""
    return float(
        np.mean(
            [len(set(a) & set(b)) / len(set(a)) if a else 0.0 for a, b in zip(r, s, strict=True)]
        )
    )


def overlap(r: Sequence[Sequence[str]], s: Sequence[Sequence[str]]) -> float:
    """The mean over payments of |R ∩ S| / |R ∪ S|: unlike agreement, it also counts the codes in S
    that R leaves out. A payment with no codes at all scores 0."""
    return float(
        np.mean([len(set(a) & set(b)) / max(1, len({*a, *b})) for a, b in zip(r, s, strict=True)])
    )


@suite_test("EXPL-002")
def expl_002(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    """R is the scorer's model reason codes (scorer.jar parity) and S the codes of the 3 features
    with the largest positive SHAP values, on up to max_payments held test payments. Both name a
    feature's value with the same table, so the test compares which features each picks. A model
    that holds payments for one main reason makes agreement easy, so the details also carry the
    overlap, and the agreement of giving every payment S's commonest code."""
    if ev.domain == "credit":
        return Outcome(TestStatus.NA, details={"reason": scorer_jar.BATCH_ONLY})
    cfg = thresholds["EXPL-002"]
    threshold = f"WARN below {cfg['warn_below']}"
    held = np.flatnonzero(ev.held)
    if not held.size:
        return Outcome(TestStatus.NA, None, threshold, {"reason": "no held test payments"})
    rows = held[sample(held.size, cfg["max_payments"], cfg["seed"])]
    x = ev.dataset.matrix("test")[0][rows]
    uetrs = ev.dataset.frame.filter(pl.col("split") == "test")["uetr"].gather(rows).to_list()
    with scorer_jar.model_files(ev.artifacts.onnx, ev.artifacts.meta) as (onnx, meta):
        fixture = onnx.with_name("fixture.jsonl")
        fixture.write_text(
            "".join(
                json.dumps({"uetr": u, "features": [float(v) for v in row]}) + "\n"
                for u, row in zip(uetrs, x, strict=True)
            )
        )
        lines, _ = scorer_jar.parity(ev.scorer_cmd, onnx, meta, fixture=fixture)
    if [line["uetr"] for line in lines] != uetrs:
        raise scorer_jar.ScorerJarError("parity returned other payments than it was given")
    r = [line["reasons"] for line in lines]
    reference, spec = ev.artifacts.meta["reason_reference"], ev.dataset.spec
    shap_rows = _shap(ev.artifacts.model, x)
    s = [top_codes(a, v, reference, spec) for a, v in zip(shap_rows, x, strict=True)]
    value = agreement(r, s)
    status = TestStatus.WARN if not value >= cfg["warn_below"] else TestStatus.PASS
    commonest = Counter(code for codes in s for code in codes).most_common(1)
    code, n = commonest[0] if commonest else (None, 0)
    return Outcome(
        status, value, threshold,
        {"payments": int(rows.size), "without_reasons": sum(not a for a in r),
         "overlap": overlap(r, s), "commonest_code": code, "commonest_code_agreement": n / len(s)},
    )  # fmt: skip
