"""PAR-001 and PAR-002 (spec 10.6; plan D5, D9): the ONNX graph against the scikit-learn model it
was exported from, and the Java scorer against the golden vectors through `scorer.jar parity`."""

from collections.abc import Mapping
from typing import Any

import numpy as np

from rg_common.inventory import TestStatus
from rg_wb import scorer_jar
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test


@suite_test("PAR-001")
def par_001(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    """Max |ONNX - predict_proba| fraud probability over the test split."""
    limit = thresholds["PAR-001"]["fail_above"]
    threshold = f"FAIL above {limit}"
    x, _ = ev.dataset.matrix("test")
    if not len(x):
        return Outcome(TestStatus.FAIL, None, threshold, {"reason": "no test rows"})
    value = float(np.max(np.abs(ev.raw["test"] - ev.artifacts.model.predict_proba(x)[:, 1])))
    status = TestStatus.PASS if value <= limit else TestStatus.FAIL  # a NaN fails
    return Outcome(status, value, threshold, {"rows": len(x)})


@suite_test("PAR-002")
def par_002(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    """FAIL when the scorer reports a failing golden row (its raw score, or the calibration check
    its load-time smoke test makes, Ruling R15) or max_raw_diff is above the limit."""
    if ev.domain == "credit":
        return Outcome(TestStatus.NA, details={"reason": scorer_jar.BATCH_ONLY})
    limit = thresholds["PAR-002"]["fail_above"]
    with scorer_jar.model_files(ev.artifacts.onnx, ev.artifacts.meta) as (onnx, meta):
        _, summary = scorer_jar.parity(ev.scorer_cmd, onnx, meta, golden=True)
    value = float(summary["max_raw_diff"])
    # No golden vector is no evidence; a scorer failure is a model a normal load would refuse.
    passed = summary["rows"] > 0 and summary["failures"] == 0 and value <= limit
    return Outcome(
        TestStatus.PASS if passed else TestStatus.FAIL, value, f"FAIL above {limit}", summary
    )
