"""The test registry: the 22-test catalogue of spec 10.6, the tests registered so far, and the
tier-aware runner."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from rg_common.inventory import TestStatus
from rg_wb.evidence import Evidence
from rg_wb.tiers import required

# Titles are spec 10.6's verbatim, except PERF-004 (plan decision D8). The ground-truth prefix is
# assembled so that only data.py spells it (G8).
_PREFIX = "gt" + "_"
CATALOGUE: dict[str, str] = {
    "DATA-001": "Feature null and sentinel rates within the ranges declared in the spec",
    "DATA-002": "Label maturity: no training row created after the as-of day minus the maturity period",  # noqa: E501
    "DATA-003": "Train, validation and test windows don't overlap and are in time order",
    "DATA-004": "No duplicate UETRs in the dataset",
    "DATA-005": f"No `{_PREFIX}` column reachable from the training code path "
    "(static check plus dataset column check)",
    "PERF-001": "Test PR-AUC with day-block bootstrap 95% CI",
    "PERF-002": "Recall and value detection rate at `t_hold`",
    "PERF-003": "Champion against logistic regression baseline",
    "PERF-004": "Daily recall across the test window",  # D8, not weekly
    "CAL-001": "Calibration slope and intercept",
    "CAL-002": "Brier score against baseline",
    "STAB-001": "Score PSI, train against test",
    "STAB-002": "Per-feature CSI, train against test",
    "ROB-001": "Sensitivity: perturb each feature by ±10% (or flip binaries), measure the share of HOLD decisions that change",  # noqa: E501
    "ROB-002": "Direction check: partial dependence direction matches `expected_direction`",
    "EXPL-001": "Global SHAP importance computed and charted",
    "EXPL-002": "Reason-code agreement with SHAP top-3 on held test payments",
    "PAR-001": "ONNX against scikit-learn, max absolute difference",
    "PAR-002": "Java scorer against Python on the golden fixture (via `scorer.jar parity`)",
    "OPS-001": "In-process scoring latency p99 (via `scorer.jar bench`)",
    "FAIR-001": "Fairness",
    "DOC-001": "Model card completeness (every `model_meta.json` field present and non-empty)",
}
CATALOGUE_ORDER = list(CATALOGUE)
# The same tests in a loan report's words (ADR-016).
_CREDIT_TITLES = {
    "DATA-004": "No duplicate loans in the dataset",
    "PERF-001": "Test PR-AUC with quarter-block bootstrap 95% CI",
    "PERF-002": "Recall and share of defaulted dollars referred at `t_hold`",
    "PERF-003": "Model against logistic regression baseline",
    "PERF-004": "Recall by origination quarter across the test window",
    "EXPL-002": "Reason-code agreement with SHAP top-3 on referred test loans",
}


def catalogue(domain: str) -> dict[str, str]:
    """Each test's title, in the domain's words."""
    return CATALOGUE | (_CREDIT_TITLES if domain == "credit" else {})


_YAML = Path(__file__).with_name("thresholds.yaml")


class SuiteTestMissing(Exception):
    """The tier requires a test that has no implementation registered."""


@dataclass(frozen=True)
class Outcome:
    status: TestStatus
    value: float | None = None
    threshold: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SuiteTest:
    id: str
    title: str
    run: Callable[[Evidence, Mapping[str, Any]], Outcome]


TESTS: dict[str, SuiteTest] = {}


def suite_test(
    test_id: str,
) -> Callable[[Callable[[Evidence, Mapping[str, Any]], Outcome]], Callable[..., Outcome]]:
    """Registers the decorated function under a catalogue ID. It is returned unchanged."""

    def register(fn: Callable[[Evidence, Mapping[str, Any]], Outcome]) -> Callable[..., Outcome]:
        TESTS[test_id] = SuiteTest(test_id, CATALOGUE[test_id], fn)
        return fn

    return register


def load_thresholds() -> dict[str, Any]:
    return dict(yaml.safe_load(_YAML.read_text()))


SUITE_VERSION: str = load_thresholds()["suite_version"]


def run_suite(evidence: Evidence, tier: int, thresholds: Mapping[str, Any]) -> dict[str, Outcome]:
    """Every catalogue test in order. One the tier doesn't require is NA and not run; one it
    requires with no implementation raises SuiteTestMissing before anything runs."""
    needed = [t for t in CATALOGUE_ORDER if required(t, tier)]
    if missing := [t for t in needed if t not in TESTS]:
        raise SuiteTestMissing(f"no implementation registered for {', '.join(missing)}")
    skipped = Outcome(TestStatus.NA, details={"reason": f"not required at Tier {tier}"})
    return {
        t: TESTS[t].run(evidence, thresholds) if t in needed else skipped for t in CATALOGUE_ORDER
    }
