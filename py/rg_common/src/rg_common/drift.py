"""Binning and PSI shared by the workbench's stability tests and the monitor: quantile bin edges
fixed on a reference sample, each sample's share per bin, and PSI from two sets of shares."""

import numpy as np
import numpy.typing as npt

Floats = npt.NDArray[np.float64]


def bin_edges(expected: Floats, bins: int) -> Floats:
    """The unique interior deciles of the expected sample (observed values, no interpolation),
    less any at its maximum, which would only make an empty top bin. A binary feature ends up
    with one edge, so two bins."""
    edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)[1:-1], method="lower"))
    return edges[edges < expected.max()]


def shares(values: Floats, edges: Floats) -> Floats:
    """Each bin's share of values, unfloored. An empty sample has no shares: all NaN."""
    if values.size == 0:
        return np.full(edges.size + 1, np.nan)
    n = np.bincount(np.searchsorted(edges, values, side="left"), minlength=edges.size + 1)
    return n / values.size


def psi_from_shares(expected: Floats, actual: Floats, floor: float) -> float:
    e, a = np.maximum(expected, floor), np.maximum(actual, floor)  # np.maximum keeps NaN
    return float(np.sum((a - e) * np.log(a / e)))


def psi(expected: Floats, actual: Floats, bins: int, floor: float) -> float:
    edges = bin_edges(expected, bins)
    return psi_from_shares(shares(expected, edges), shares(actual, edges), floor)
