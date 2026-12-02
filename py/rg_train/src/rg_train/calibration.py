"""Isotonic calibration as a table, and the hold and block thresholds (spec 8.5, 8.6; M3 plan
D3). calibrate() is the one interpolation the Java scorer copies in M4."""

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from sklearn.isotonic import IsotonicRegression

Floats = npt.NDArray[np.float64]


@dataclass(frozen=True)
class CalibrationTable:
    thresholds: list[float]  # raw scores, increasing
    values: list[float]  # calibrated scores at those raw scores


def fit_calibration(raw: npt.ArrayLike, y: npt.ArrayLike) -> CalibrationTable:
    iso = IsotonicRegression(out_of_bounds="clip").fit(raw, y)
    return CalibrationTable(iso.X_thresholds_.tolist(), iso.y_thresholds_.tolist())


def calibrate(raw: npt.ArrayLike, table: CalibrationTable) -> Floats:
    """Linear interpolation between table points, clipped to the end values outside them."""
    return np.interp(np.asarray(raw, dtype=np.float64), table.thresholds, table.values)


def _at_or_above(scores: Floats) -> tuple[Floats, npt.NDArray[np.int64]]:
    """Each distinct score, ascending, and how many scores are at or above it."""
    ordered = np.sort(scores)
    distinct = np.unique(ordered)
    return distinct, ordered.size - np.searchsorted(ordered, distinct)


def hold_threshold(scores: npt.ArrayLike, rate: float = 0.005) -> float:
    """The lowest distinct score s with mean(scores >= s) <= rate; a payment is held when its
    score is >= s. If even the top score's ties exceed the rate, the threshold sits just above
    it and nothing is held."""
    s = np.asarray(scores, dtype=np.float64)
    distinct, count = _at_or_above(s)
    ok = np.flatnonzero(count <= rate * s.size)
    return float(distinct[ok[0]]) if ok.size else float(np.nextafter(s.max(), np.inf))


def block_threshold(
    scores: npt.ArrayLike, y: npt.ArrayLike, precision: float = 0.9, max_rate: float = 0.001
) -> float | None:
    """The lowest distinct score s where the payments at or above it have precision >= precision
    and are at most max_rate of all payments; None when no score meets both (never block)."""
    s = np.asarray(scores, dtype=np.float64)
    labels = np.asarray(y, dtype=np.int64)
    order = np.argsort(s, kind="stable")
    ordered = s[order]
    fraud_above = np.concatenate([np.cumsum(labels[order][::-1])[::-1], [0]])
    distinct = np.unique(ordered)
    first = np.searchsorted(ordered, distinct)
    count = s.size - first
    ok = np.flatnonzero((fraud_above[first] >= precision * count) & (count <= max_rate * s.size))
    return float(distinct[ok[0]]) if ok.size else None
