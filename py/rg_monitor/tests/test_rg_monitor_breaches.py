from typing import Any

import pytest

from rg_common.inventory import Severity
from rg_monitor.breaches import Breach, breaches

REF = {"test_recall_at_t_hold": 0.8}


def today(**kw: Any) -> dict[str, Any]:
    base = {
        "score_psi": 0.0,
        "csi": {},
        "hold_rate": 0.005,
        "early_recall": None,
        "dlq_rate": 0.0,
    }
    return base | kw


def kinds(r: tuple[list[Breach], list[str]]) -> set[tuple[str, str | None, Severity]]:
    return {(b.metric, b.feature, b.severity) for b in r[0]}


def test_psi_over_025_is_high() -> None:
    b, _ = breaches(today(score_psi=0.26), None, REF)
    assert kinds(([*b], [])) == {("score_psi", None, Severity.HIGH)}


def test_psi_watch_band_no_breach() -> None:
    b, notes = breaches(today(score_psi=0.14), None, REF)
    assert b == [] and any("0.14" in n and "watch" in n for n in notes)


def test_csi_names_every_feature_over_025() -> None:
    b, _ = breaches(today(csi={"a": 0.3, "b": 0.1, "c": 0.9}), None, REF)
    assert kinds((b, [])) == {("csi", "a", Severity.MEDIUM), ("csi", "c", Severity.MEDIUM)}


def test_hold_rate_needs_two_days() -> None:
    out = today(hold_rate=0.02)
    assert breaches(out, None, REF)[0] == []
    assert breaches(out, {"hold_rate": None}, REF)[0] == []
    assert breaches(out, {"hold_rate": 0.005}, REF)[0] == []
    assert kinds((breaches(out, {"hold_rate": 0.0001}, REF)[0], [])) == {
        ("hold_rate", None, Severity.MEDIUM)
    }


def test_early_recall_drop() -> None:
    b, _ = breaches(today(early_recall=0.5), None, REF)
    assert kinds((b, [])) == {("early_recall", None, Severity.HIGH)}
    assert b[0].value == pytest.approx(0.375)
    assert breaches(today(early_recall=0.6), None, REF)[0] == []


def test_empty_label_window_is_na_and_opens_nothing() -> None:
    assert breaches(today(early_recall=None), None, REF) == ([], [])


def test_early_recall_without_test_recall_cannot_breach() -> None:
    for ref in ({"test_recall_at_t_hold": None}, {"test_recall_at_t_hold": 0.0}):
        b, notes = breaches(today(early_recall=0.0), None, ref)
        assert b == [] and notes


def test_no_decisions_all_na() -> None:
    t: dict[str, Any] = {
        "score_psi": None,
        "csi": {},
        "hold_rate": None,
        "early_recall": None,
        "dlq_rate": None,
    }
    assert breaches(t, {"hold_rate": None}, REF) == ([], [])


def test_dlq_over_half_percent_is_medium() -> None:
    b, _ = breaches(today(dlq_rate=0.006), None, REF)
    assert kinds((b, [])) == {("dlq_rate", None, Severity.MEDIUM)}
    assert breaches(today(dlq_rate=0.005), None, REF)[0] == []


def test_matured_metrics_never_breach() -> None:
    t = today(matured_recall=0.0, matured_precision=0.0, duplicates=9)
    assert breaches(t, None, REF) == ([], [])


def test_exact_boundaries() -> None:
    b, notes = breaches(today(score_psi=0.25), None, REF)
    assert b == [] and notes
    for rate in (0.0025, 0.01):
        assert breaches(today(hold_rate=rate), {"hold_rate": rate}, REF)[0] == []
