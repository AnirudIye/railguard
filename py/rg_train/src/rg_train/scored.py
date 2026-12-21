"""A model scored on the test split, with thresholds set on validation (spec 8.5, 8.6; M3 plan
D3, D4). The evaluation (evaluate.py) measures each ScoredModel on its own."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

from rg_train.calibration import (
    CalibrationTable,
    block_threshold,
    calibrate,
    fit_calibration,
    hold_threshold,
)
from rg_train.dataset import Dataset
from rg_train.export import onnx_probability

Bools = npt.NDArray[np.bool_]
Floats = npt.NDArray[np.float64]


@dataclass(frozen=True)
class ScoredModel:
    name: str
    kind: Literal["probability", "binary"]
    raw: Floats  # test-split scores the ranking metrics use (0/1 for a binary model)
    calibrated: Floats | None
    held: Bools  # HOLD on the test split (BLOCK beats HOLD, so blocked rows aren't held)
    blocked: Bools
    t_hold: float | None
    t_block: float | None
    calibration: CalibrationTable | None
    valid_hold_rate: float | None = None  # the real rate at t_hold; plateaus can push it lower


def binary_model(name: str, held: Bools) -> ScoredModel:
    """A model that only says held or not, like the rules-only baseline."""
    return ScoredModel(
        name, "binary", held.astype(np.float64), None, held, np.zeros_like(held), None, None, None
    )


def probability_model(
    name: str,
    predict: Callable[[npt.NDArray[np.float32]], Floats],
    dataset: Dataset,
    *,
    hold_rate: float = 0.005,
    block: bool = True,
) -> ScoredModel:
    """Calibrate on validation, set t_hold and t_block there, then score the test split.
    predict maps the float32 feature matrix to fraud probabilities. With block False the model
    never blocks."""
    xv, yv = dataset.matrix("valid")
    raw_valid = predict(xv)
    table = fit_calibration(raw_valid, yv)
    valid = calibrate(raw_valid, table)
    t_hold = hold_threshold(valid, hold_rate)
    t_block = block_threshold(valid, yv) if block else None
    raw = np.asarray(predict(dataset.matrix("test")[0]), dtype=np.float64)
    calibrated = calibrate(raw, table)
    blocked = calibrated >= t_block if t_block is not None else np.zeros(raw.size, dtype=bool)
    held = (calibrated >= t_hold) & ~blocked
    rate = float((valid >= t_hold).mean())
    return ScoredModel(
        name, "probability", raw, calibrated, held, blocked, t_hold, t_block, table, rate
    )


def score_champion(onnx_bytes: bytes, dataset: Dataset) -> ScoredModel:
    """The champion scored by its exported ONNX graph, the scores the scorer will compute, so the
    calibration table, thresholds, evaluation and golden vectors all match what ships."""
    return probability_model("champion", lambda x: onnx_probability(onnx_bytes, x), dataset)
