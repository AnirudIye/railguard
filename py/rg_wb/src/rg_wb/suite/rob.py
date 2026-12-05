"""ROB-001 and ROB-002 (spec 10.6, plan D9): how many HOLD decisions a nudge to one feature changes,
and whether each feature's partial dependence runs the way the spec expects. Both rescore with the
champion's ONNX graph and calibration, the path that made Evidence.held."""

from collections.abc import Mapping
from typing import Any

import numpy as np
import numpy.typing as npt

from rg_common.features import load_feature_spec
from rg_common.inventory import TestStatus
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.export import onnx_probability
from rg_train.scored import Bools
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test


def sample(n: int, k: int, seed: int) -> npt.NDArray[np.int64]:
    """Up to k of n row indices, drawn with the seed, in row order."""
    return np.sort(np.random.default_rng(seed).choice(n, size=min(k, n), replace=False))


def _held(ev: Evidence, x: npt.NDArray[np.float32]) -> Bools:
    meta = ev.artifacts.meta
    calibrated = calibrate(
        onnx_probability(ev.artifacts.onnx, x), CalibrationTable(**meta["calibration"])
    )
    return calibrated >= float(meta["t_hold"])


@suite_test("ROB-001")
def rob_001(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    """Each continuous feature times 1 - p and 1 + p, each 0/1 feature flipped, sentinels left
    alone. A feature's share is the rows whose held status changes over the rows held before,
    the larger of its two nudges."""
    cfg = thresholds["ROB-001"]
    p = cfg["perturbation"]
    threshold = f"WARN if any feature changes > {cfg['warn_flip_share']} of HOLD decisions"
    held = int(ev.held.sum())
    if not held:
        return Outcome(TestStatus.NA, None, threshold, {"reason": "no held test payments"})
    x, _ = ev.dataset.matrix("test")
    share: dict[str, float] = {}
    for i, f in enumerate(load_feature_spec().features):
        col = x[:, i]
        # The spec defines every 0/1 feature, and only those, as "1 if ..., else 0".
        nudges = [1 - col] if f.definition.startswith("1 if") else [col * (1 - p), col * (1 + p)]
        if f.missing_value is not None:
            at_sentinel = col == np.float32(f.missing_value)
            nudges = [np.where(at_sentinel, col, nudge) for nudge in nudges]
        changed = 0
        for nudge in nudges:
            nudged = x.copy()
            nudged[:, i] = nudge
            changed = max(changed, int((_held(ev, nudged) != ev.held).sum()))
        share[f.name] = changed / held
    worst = max(share, key=share.__getitem__)
    status = TestStatus.WARN if share[worst] > cfg["warn_flip_share"] else TestStatus.PASS
    return Outcome(status, share[worst], threshold, {"flip_share": share, "worst": worst})


@suite_test("ROB-002")
def rob_002(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    """Partial dependence on seeded test rows over the deciles of each feature's non-sentinel
    values. A mismatch is direction up observed as down, or down as up, or a NaN curve; a flat
    line isn't."""
    cfg = thresholds["ROB-002"]
    threshold = "WARN on any partial dependence against expected_direction"
    x, _ = ev.dataset.matrix("test")
    x = x[sample(len(x), cfg["rows"], cfg["seed"])]
    deciles = np.linspace(10, 90, cfg["grid"])
    curves: dict[str, dict[str, list[float]]] = {}
    skipped: dict[str, str] = {}
    mismatches: list[str] = []
    for i, f in enumerate(load_feature_spec().features):
        if f.expected_direction == "none":
            skipped[f.name] = "direction none"
            continue
        values = x[:, i]
        if f.missing_value is not None:
            values = values[values != np.float32(f.missing_value)]
        grid = np.unique(np.percentile(values, deciles, method="lower")) if values.size else values
        if grid.size < 2:
            skipped[f.name] = "fewer than 2 grid points"
            continue
        stacked = np.repeat(x[None], grid.size, axis=0)  # every row once per grid point
        stacked[:, :, i] = grid[:, None]
        raw = onnx_probability(ev.artifacts.onnx, stacked.reshape(-1, x.shape[1]))
        mean_raw = raw.reshape(grid.size, -1).mean(axis=1)
        curves[f.name] = {"grid": grid.tolist(), "mean_raw": mean_raw.tolist()}
        observed = np.sign(mean_raw[-1] - mean_raw[0])
        # A curve with a NaN shows no direction, so it can't pass as matching one.
        if np.isnan(mean_raw).any() or observed == {"up": -1, "down": 1}[f.expected_direction]:
            mismatches.append(f.name)
    if not curves:
        reason = "no feature has a direction and 2 grid points"
        return Outcome(TestStatus.NA, None, threshold, {"reason": reason, "skipped": skipped})
    status = TestStatus.WARN if mismatches else TestStatus.PASS
    return Outcome(
        status, len(mismatches), threshold,
        {"mismatches": mismatches, "partial_dependence": curves, "skipped": skipped},
    )  # fmt: skip
