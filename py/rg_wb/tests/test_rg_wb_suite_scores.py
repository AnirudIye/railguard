from typing import Any

import numpy as np
import pytest

from rg_common.features import load_feature_spec
from rg_common.inventory import TestStatus
from rg_wb.evidence import Evidence
from rg_wb.suite import CATALOGUE_ORDER, TESTS, SuiteTestMissing, load_thresholds, run_suite
from rg_wb.suite.perf import perf_004
from rg_wb.suite.registry import Outcome
from rg_wb.suite.stab import bin_edges, psi


def fake_evidence(
    champion: dict[str, Any] | None = None,
    rules: dict[str, Any] | None = None,
    logistic: dict[str, Any] | None = None,
) -> Evidence:
    """An Evidence whose recomputed numbers are only the ones given."""
    recomputed = {
        "champion": champion or {},
        "rules_only": rules or {},
        "logistic_regression": logistic or {},
    }
    none: Any = None
    return Evidence(none, none, none, none, none, none, none, recomputed, [], "", True)


def run_one(test_id: str, ev: Evidence) -> Outcome:
    return TESTS[test_id].run(ev, load_thresholds())


def test_perf_rules_on_known_numbers() -> None:
    ev = fake_evidence(
        champion={
            "pr_auc_ci.low": 0.3,
            "pr_auc_ci.high": 0.5,
            "recall_at_rules_hold_rate.recall": 0.9,
        },
        rules={"pr_auc": 0.001, "at_t_hold.recall": 0.07},
        logistic={"pr_auc": 0.6},
    )
    assert run_one("PERF-001", ev).status is TestStatus.PASS
    assert run_one("PERF-002", ev).status is TestStatus.PASS
    assert run_one("PERF-003", ev).status is TestStatus.FAIL  # 0.5 < 0.6: CI entirely below


def test_perf_rules_fail_the_other_way() -> None:
    ev = fake_evidence(
        champion={
            "pr_auc_ci.low": 0.3,
            "pr_auc_ci.high": 0.7,
            "recall_at_rules_hold_rate.recall": 0.05,
        },
        rules={"pr_auc": 0.4, "at_t_hold.recall": 0.07},
        logistic={"pr_auc": 0.6},
    )
    assert run_one("PERF-001", ev).status is TestStatus.FAIL
    assert run_one("PERF-002", ev).status is TestStatus.FAIL
    assert run_one("PERF-003", ev).status is TestStatus.PASS


def test_perf_004_skips_days_without_fraud() -> None:  # D8
    out = perf_004(days=[49, 49, 50, 50, 51], y=[1, 0, 0, 0, 1], held=[1, 0, 0, 0, 0], share=0.5)
    assert out.details["daily_recall"] == {49: 1.0, 50: None, 51: 0.0}
    assert out.status is TestStatus.WARN


def test_perf_004_passes_when_every_day_is_near_the_mean() -> None:
    out = perf_004(days=[1, 1, 2, 2], y=[1, 1, 1, 1], held=[1, 0, 1, 0], share=0.5)
    assert out.status is TestStatus.PASS
    assert perf_004(days=[1], y=[0], held=[0], share=0.5).status is TestStatus.NA


@pytest.mark.parametrize(
    ("slope", "intercept", "status"),
    [
        (1.0, 0.0, TestStatus.PASS),
        (0.79, 0.0, TestStatus.FAIL),
        (1.2, 0.5, TestStatus.PASS),
        (1.21, 0.0, TestStatus.FAIL),
        (1.0, -0.51, TestStatus.FAIL),
    ],
)
def test_cal_001_bounds(slope: float, intercept: float, status: TestStatus) -> None:
    ev = fake_evidence(champion={"calibration_slope": slope, "calibration_intercept": intercept})
    assert run_one("CAL-001", ev).status is status


def test_cal_002_warns_when_worse_than_the_logistic_baseline() -> None:
    assert (
        run_one("CAL-002", fake_evidence({"brier": 0.01}, logistic={"brier": 0.02})).status
        is TestStatus.PASS
    )
    assert (
        run_one("CAL-002", fake_evidence({"brier": 0.03}, logistic={"brier": 0.02})).status
        is TestStatus.WARN
    )


def test_psi_of_identical_samples_is_zero_and_of_shifted_ones_fails() -> None:
    rng = np.random.default_rng(1)
    a = rng.normal(size=50_000)
    assert psi(a, a, bins=10, floor=1e-4) == pytest.approx(0.0, abs=1e-12)
    assert psi(a, a + 1.0, bins=10, floor=1e-4) > 0.25


def test_csi_bins_a_binary_feature_in_two() -> None:
    binary = np.array([0.0] * 700 + [1.0] * 300)
    assert len(bin_edges(binary, 10)) + 1 == 2
    assert len(bin_edges(np.arange(1000.0), 10)) + 1 == 10
    assert psi(binary, binary, bins=10, floor=1e-4) == pytest.approx(0.0, abs=1e-12)


def test_stab_outcomes_on_the_small_model(small_evidence: Evidence) -> None:
    assert run_one("STAB-001", small_evidence).value is not None
    out = run_one("STAB-002", small_evidence)
    assert set(out.details["csi"]) == set(load_feature_spec().names)
    assert out.value == max(out.details["csi"].values())


@pytest.mark.xfail(strict=True, raises=SuiteTestMissing, reason="PAR-001 lands in Task 8")
def test_tier_3_marks_rob_na(small_evidence: Evidence) -> None:
    out = run_suite(small_evidence, 3, load_thresholds())
    assert list(out) == CATALOGUE_ORDER and out["ROB-001"].status is TestStatus.NA
    assert "not required at Tier 3" in out["ROB-001"].details["reason"]
