"""The drift demo's timeline builder (M8 Task 10), from synthetic inventory rows. Synthetic data."""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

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
