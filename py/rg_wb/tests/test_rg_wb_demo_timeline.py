"""The drift demo's timeline builder (M8 Task 10), from synthetic inventory rows. Synthetic data."""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast

DEMO = Path(__file__).resolve().parents[3] / "scripts" / "demo.py"


def _demo() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo", DEMO)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(day: int, version: int, recall: float | None, *breaches: str) -> dict[str, Any]:
    return {
        "sim_day": day,
        "version": version,
        "mode": "CHAMPION",
        "metrics": {"early_recall": recall, "early_recall_labels": 40},
        "breaches": [
            {"metric": m, "severity": s, "feature": None}
            for s, m in (b.split(":") for b in breaches)
        ],
    }


def test_demo_timeline_shape() -> None:
    demo = _demo()
    runs = [
        _run(85, 1, 0.95, "MEDIUM:csi"),
        _run(109, 1, 0.80, "MEDIUM:csi"),
        _run(110, 1, 0.64, "HIGH:early_recall", "MEDIUM:csi"),
        _run(120, 1, 0.60),
        _run(121, 2, None),
        _run(127, 2, 0.91),
        {**_run(118, 2, 0.5, "HIGH:early_recall"), "mode": "SHADOW"},  # shadow runs don't count
    ]
    findings = [
        {"id": 3, "severity": "MEDIUM", "metric": "csi", "first_sim_day": 85, "version": 1},
        {"id": 9, "severity": "HIGH", "metric": "early_recall", "first_sim_day": 110,
         "version": 1},
    ]  # fmt: skip
    requests = [
        {"id": 1, "reason_finding_id": 9, "breach_sim_day": 110, "released_sim_day": 116,
         "release_reason": "labels", "result_version": 2},
    ]  # fmt: skip
    t = demo.build_timeline(
        drift_start=100,
        runs=runs,
        findings=findings,
        requests=requests,
        steps={"submitted": 116, "shadow": 116, "champion": 120},
        honesty={
            k: {"note": "ground truth", "days": d, "payments": 10, "held": h, "recall": h / 10}
            for k, d, h in (("before", [100, 120], 2), ("after", [121, 127], 7))
        },
        gaps={"rules_only_between_models": 0},
        planted=False,
    )
    assert t["first_breach"] == {"day": 110, "metric": "early_recall", "severity": "HIGH"}
    assert t["finding"] == {"id": 9, "open_day": 110, "metric": "early_recall"}
    assert t["release"] == {"day": 116, "condition": "labels"}
    assert t["v2"] == {"version": 2, "submitted_day": 116, "shadow_day": 116, "champion_day": 120}
    assert t["days_from_drift"] == {"first_breach": 10, "finding": 10, "release": 16,
                                    "submitted": 16, "shadow": 16, "champion": 20}  # fmt: skip
    assert t["early_recall"] == {
        "before_swap": {"version": 1, "day": 120, "value": 0.60, "labels": 40},
        "after_swap": {"version": 2, "day": 127, "value": 0.91, "labels": 40},
        "lift": {"lifted": True, "reason": "v2 lifted early recall: 0.910 > 0.600"},
    }
    assert t["honesty"]["after"]["recall"] == 0.7
    assert t["planted"] is False and t["missing"] == []
    table = demo.timeline_table(t)
    assert "first HIGH breach" in table and "early_recall" in table and "+20" in table
    assert "0.700 (7 of 10)" in table and "PLANTED" not in table


def test_demo_timeline_names_what_is_missing() -> None:
    demo = _demo()
    t = demo.build_timeline(
        drift_start=100, runs=[_run(85, 1, 0.95)], findings=[], requests=[],
        steps={"submitted": None, "shadow": None, "champion": None},
        honesty=None, gaps=None, planted=False,
    )  # fmt: skip
    assert t["first_breach"] is None and t["v2"]["version"] is None
    assert t["early_recall"]["after_swap"] is None
    assert {"first_breach", "finding", "release", "champion"} <= set(t["missing"])
    assert "n/a" in demo.timeline_table(t)


def _swap(demo: ModuleType, pre: float | None, post: float | None) -> dict[str, Any]:
    """A timeline whose v1 champion run on the swap day and v2's last champion run have these
    early recalls (None: too few labels), with the smoke run's compare-shadow summary."""
    shadow = {"payments": 63382, "sim_days": 3, "agreement": 0.9997,
              "hold_rate": {"champion": 0.00068, "challenger": 0.00038},
              "score_psi": {"value": 1.763, "reason": None},
              "early_recall": {"champion": None, "challenger": None, "labels": 0}}  # fmt: skip
    return cast(
        dict[str, Any],
        demo.build_timeline(
            drift_start=100, runs=[_run(120, 1, pre), _run(127, 2, post)], findings=[],
            requests=[{"id": 1, "reason_finding_id": None, "breach_sim_day": 110,
                       "released_sim_day": 116, "release_reason": "labels", "result_version": 2}],
            steps={"submitted": 116, "shadow": 116, "champion": 120},
            honesty=None, gaps=None, planted=False, shadow=shadow,
        ),
    )  # fmt: skip


def test_the_timeline_shows_the_shadow_comparison() -> None:
    demo = _demo()
    t = _swap(demo, 0.46, 0.91)
    assert t["shadow_comparison"]["score_psi"]["value"] == 1.763
    table = demo.timeline_table(t)
    assert "shadow comparison over 3 sim-days: agreement 0.9997, score PSI 1.763" in table
    assert "early recall champion NA, challenger NA (0 labels)" in table
    assert "v2 lifted early recall: 0.910 > 0.460" in table


def test_full_mode_fails_unless_v2_lifts_early_recall() -> None:
    demo = _demo()

    def recall_reasons(t: dict[str, Any], smoke: bool) -> list[str]:
        return [w for w in demo.verdict(t, smoke=smoke) if "early recall" in w]

    assert recall_reasons(_swap(demo, 0.46, 0.91), smoke=False) == []
    for pre, post, why in (
        (0.461, 0.006, "0.006 is not above v1's pre-swap 0.461"),
        (0.5, 0.5, "0.500 is not above v1's pre-swap 0.500"),
        (0.5, None, "v2's post-swap early recall is missing"),
        (None, 0.9, "v1's pre-swap early recall is missing"),
    ):
        t = _swap(demo, pre, post)
        assert any(why in w for w in recall_reasons(t, smoke=False)), (pre, post)
        assert recall_reasons(t, smoke=True) == []  # smoke only prints it
        assert why in demo.timeline_table(t)
    no_v2 = demo.build_timeline(
        drift_start=100, runs=[_run(85, 1, 0.95)], findings=[], requests=[],
        steps={"submitted": None, "shadow": None, "champion": None},
        honesty=None, gaps=None, planted=False, shadow=None,
    )  # fmt: skip
    assert any(
        "v2's post-swap early recall is missing" in w for w in demo.verdict(no_v2, smoke=False)
    )
