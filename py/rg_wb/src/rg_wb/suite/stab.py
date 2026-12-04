"""STAB-001 and STAB-002 (spec 10.6, plan D9): PSI of the champion's raw score and CSI of each
feature, train against test. Bins are the train sample's deciles, shares floored at 1e-4."""

from collections.abc import Mapping
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from rg_common.features import load_feature_spec
from rg_common.inventory import TestStatus
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test

Floats = npt.NDArray[np.float64]


def bin_edges(expected: Floats, bins: int) -> Floats:
    """The unique interior deciles of the expected sample (observed values, no interpolation),
    less any at its maximum, which would only make an empty top bin. A binary feature ends up
    with one edge, so two bins."""
    edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)[1:-1], method="lower"))
    return edges[edges < expected.max()]


def psi(expected: Floats, actual: Floats, bins: int, floor: float) -> float:
    edges = bin_edges(expected, bins)

    def shares(x: Floats) -> Floats:
        if x.size == 0:  # no sample, no shares: the PSI is NaN, and no test passes on it
            return np.full(edges.size + 1, np.nan)
        n = np.bincount(np.searchsorted(edges, x, side="left"), minlength=edges.size + 1)
        return np.maximum(n / x.size, floor)

    e, a = shares(expected), shares(actual)
    return float(np.sum((a - e) * np.log(a / e)))


@suite_test("STAB-001")
def stab_001(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    cfg = thresholds["STAB-001"]
    value = psi(ev.raw["train"], ev.raw["test"], cfg["bins"], cfg["floor"])
    if np.isnan(value):  # an empty split: no number is never a pass
        return Outcome(TestStatus.FAIL, None, "PSI undefined", {"reason": "empty sample"})
    status = (
        TestStatus.PASS if value < cfg["warn"]
        else TestStatus.WARN if value <= cfg["fail"]
        else TestStatus.FAIL
    )  # fmt: skip
    return Outcome(status, value, f"PASS < {cfg['warn']}, WARN to {cfg['fail']}, FAIL above")


@suite_test("STAB-002")
def stab_002(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    cfg = thresholds["STAB-002"]
    frame = ev.dataset.frame
    train, test = frame.filter(pl.col("split") == "train"), frame.filter(pl.col("split") == "test")
    csi = {
        name: psi(
            train[name].to_numpy().astype(np.float64),
            test[name].to_numpy().astype(np.float64),
            cfg["bins"],
            cfg["floor"],
        )
        for name in load_feature_spec().names
    }
    over = sorted(n for n, v in csi.items() if not v <= cfg["warn"])  # a NaN CSI counts as over
    worst = float(np.nanmax(list(csi.values()))) if not np.isnan(list(csi.values())).all() else None
    status = TestStatus.WARN if over else TestStatus.PASS
    return Outcome(status, worst, f"WARN on any CSI > {cfg['warn']}", {"csi": csi, "over": over})
