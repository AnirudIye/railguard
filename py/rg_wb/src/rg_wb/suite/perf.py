"""PERF-001 to PERF-004 (spec 10.6). The numbers come from Evidence.recomputed, never eval.json."""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import polars as pl

from rg_common.inventory import TestStatus
from rg_credit.dataset import quarter_of
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test


def _undefined(threshold: str, **numbers: float | None) -> Outcome:
    """FAIL, not NA: an undefined number (no labelled fraud in the test split) can't show the
    model works, and NA would open no finding."""
    return Outcome(TestStatus.FAIL, None, threshold, {"reason": "undefined number", **numbers})


@suite_test("PERF-001")
def perf_001(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    low = ev.recomputed["champion"].get("pr_auc_ci.low")
    rules = ev.recomputed["rules_only"].get("pr_auc")
    if low is None or rules is None:
        return _undefined("> rules-only PR-AUC", ci_low=low, rules_pr_auc=rules)
    status = TestStatus.PASS if low > rules else TestStatus.FAIL
    return Outcome(status, low, f"> rules-only PR-AUC {rules:.6g}", {"rules_pr_auc": rules})


@suite_test("PERF-002")
def perf_002(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    champion, rules = ev.recomputed["champion"], ev.recomputed["rules_only"]
    recall = champion.get("recall_at_rules_hold_rate.recall")
    rules_recall = rules.get("at_t_hold.recall")
    if recall is None or rules_recall is None:
        return _undefined(
            ">= rules-only recall at the same hold rate", recall=recall, rules_recall=rules_recall
        )
    status = TestStatus.PASS if recall >= rules_recall else TestStatus.FAIL
    return Outcome(
        status, recall, f">= rules-only recall {rules_recall:.6g} at the same hold rate",
        {
            "recall_at_t_hold": champion.get("at_t_hold.recall"),
            "value_detection_rate_at_t_hold": champion.get("at_t_hold.value_detection_rate"),
        },
    )  # fmt: skip


@suite_test("PERF-003")
def perf_003(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    high = ev.recomputed["champion"].get("pr_auc_ci.high")
    baseline = ev.recomputed["logistic_regression"].get("pr_auc")
    if high is None or baseline is None:
        return _undefined(">= logistic PR-AUC", ci_high=high, baseline_pr_auc=baseline)
    status = TestStatus.PASS if high >= baseline else TestStatus.FAIL
    return Outcome(status, high, f">= logistic PR-AUC {baseline:.6g}", {"baseline": baseline})


def perf_004(
    days: Sequence[int], y: Sequence[int], held: Sequence[int], share: float,
    *, period: str = "daily", event: str = "fraud",
) -> Outcome:  # fmt: skip
    """D8: daily recall; WARN if any day is below share x the mean of the days with fraud.
    A day with no fraud is None and stays out of the mean."""
    frame = pl.DataFrame({"day": days, "y": y, "held": held}).group_by("day").agg(
        fraud=pl.col("y").sum(), caught=(pl.col("y") * pl.col("held")).sum()
    ).sort("day")  # fmt: skip
    daily = {
        int(d): (c / f if f else None)
        for d, f, c in zip(frame["day"], frame["fraud"], frame["caught"], strict=True)
    }
    rates = [r for r in daily.values() if r is not None]
    # D8's NA: the rule compares days with fraud, so with none it has nothing to compare. A test
    # split without fraud already FAILs PERF-001 to PERF-003 and CAL-001.
    if not rates:
        return Outcome(
            TestStatus.NA, details={"reason": f"no {event} in the window", "daily_recall": daily}
        )
    floor = share * float(np.mean(rates))
    status = TestStatus.WARN if min(rates) < floor else TestStatus.PASS
    return Outcome(status, min(rates), f">= {share} x mean {period} recall ({floor:.6g})",
                   {"daily_recall": daily})  # fmt: skip


@suite_test("PERF-004")
def _perf_004(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    test = ev.dataset.frame.filter(pl.col("split") == "test")
    out = perf_004(
        test["day"].to_list(),
        test["is_fraud"].cast(pl.Int8).to_list(),
        ev.held.astype(int).tolist(),
        thresholds["PERF-004"]["warn_below_share_of_mean"],
        **{"period": "quarterly", "event": "default"} if ev.domain == "credit" else {},
    )
    if ev.domain == "credit":
        recall = out.details.pop("daily_recall")
        out.details["quarterly_recall"] = {quarter_of(d): r for d, r in recall.items()}
    return out
