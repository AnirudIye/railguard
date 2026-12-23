"""CAL-001 and CAL-002 (spec 10.6), from Evidence.recomputed. An undefined number FAILs, as in
perf.py."""

from collections.abc import Mapping
from typing import Any

from rg_common.inventory import TestStatus
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test


@suite_test("CAL-001")
def cal_001(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    cfg = thresholds["CAL-001"]
    slope = ev.recomputed["champion"].get("calibration_slope")
    intercept = ev.recomputed["champion"].get("calibration_intercept")
    low, high = cfg["slope"]
    threshold = f"slope in [{low}, {high}] and |intercept| <= {cfg['intercept_abs_max']}"
    if slope is None or intercept is None:
        reason = "calibration line undefined"
        return Outcome(TestStatus.FAIL, None, threshold, {"reason": reason})
    ok = low <= slope <= high and abs(intercept) <= cfg["intercept_abs_max"]
    return Outcome(
        TestStatus.PASS if ok else TestStatus.FAIL, slope, threshold,
        {"slope": slope, "intercept": intercept},
    )  # fmt: skip


@suite_test("CAL-002")
def cal_002(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    brier = ev.recomputed["champion"].get("brier")
    baseline = ev.recomputed["logistic_regression"].get("brier")
    if brier is None or baseline is None:
        reason = "Brier score undefined"
        return Outcome(TestStatus.FAIL, None, "<= logistic Brier", {"reason": reason})
    status = TestStatus.WARN if brier > baseline else TestStatus.PASS
    return Outcome(status, brier, f"<= logistic Brier {baseline:.6g}", {"baseline": baseline})
