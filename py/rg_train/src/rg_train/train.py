"""The champion's seeded hyperparameter search (spec 8.5, M3 plan D3).

HistGradientBoostingClassifier with early stopping on the validation split, 30 random trials over
learning rate, tree size, leaf size, L2, max_iter and class weighting. The best trial has the
highest validation average precision on raw scores. With search_sample < 1 the trials fit every
fraud row plus a seeded share of legitimate rows, weighted back up, and the chosen parameters are
refitted on the whole training split.
"""

import time
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score

CLASS_WEIGHTS: list[str | dict[int, int]] = ["balanced", {0: 1, 1: 10}, {0: 1, 1: 100}]
MAX_ITERS = (200, 500, 1_000)


@dataclass(frozen=True)
class SearchResult:
    model: HistGradientBoostingClassifier
    params: dict[str, Any]
    trials: list[dict[str, Any]]
    search_sample: float


def _log_uniform(rng: np.random.Generator, low: float, high: float) -> float:
    return float(np.exp(rng.uniform(np.log(low), np.log(high))))


def draw_params(rng: np.random.Generator) -> dict[str, Any]:
    return {
        "learning_rate": _log_uniform(rng, 0.02, 0.3),
        "max_leaf_nodes": int(rng.integers(15, 128)),
        "min_samples_leaf": min(1_000, max(20, round(_log_uniform(rng, 20, 1_000)))),
        "l2_regularization": _log_uniform(rng, 1e-3, 10),
        "max_iter": int(rng.choice(MAX_ITERS)),
        "class_weight": CLASS_WEIGHTS[int(rng.integers(len(CLASS_WEIGHTS)))],
    }


def search_rows(
    y: npt.NDArray[np.int64], search_sample: float, *, seed: int
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.float64]]:
    """Rows the trials fit on, in order, and their weights: every fraud row at 1, and each
    legitimate row with probability search_sample at weight 1 / search_sample."""
    if search_sample >= 1.0:
        return np.arange(y.size, dtype=np.int64), np.ones(y.size)
    keep = (y == 1) | (np.random.default_rng([seed, 1]).random(y.size) < search_sample)
    rows = np.flatnonzero(keep).astype(np.int64)
    return rows, np.where(y[rows] == 1, 1.0, 1.0 / search_sample)


def _fit(
    params: dict[str, Any], x: Any, y: Any, xv: Any, yv: Any, seed: int, weight: Any = None
) -> HistGradientBoostingClassifier:
    model = HistGradientBoostingClassifier(
        **params, early_stopping=True, n_iter_no_change=20, random_state=seed
    )
    return model.fit(x, y, sample_weight=weight, X_val=xv, y_val=yv)


def search(
    x_train: npt.NDArray[np.float32],
    y_train: npt.NDArray[np.int64],
    x_valid: npt.NDArray[np.float32],
    y_valid: npt.NDArray[np.int64],
    *,
    seed: int,
    trials: int = 30,
    search_sample: float = 1.0,
    base_weight: npt.NDArray[np.float64] | None = None,
) -> SearchResult:
    if not y_train.any():
        raise ValueError(
            "the training split has no fraud, so there is nothing to learn; "
            "use a later as-of day or a world with more fraud"
        )
    if not y_valid.any():
        raise ValueError(
            "the validation split has no fraud, so validation average precision is undefined; "
            "use a later as-of day or a world with more fraud"
        )
    rng = np.random.default_rng(seed)
    rows, weight = search_rows(y_train, search_sample, seed=seed)
    if base_weight is not None:  # the training rule's recency weights (M8)
        weight = weight * base_weight[rows]
    xs, ys = (x_train, y_train) if search_sample >= 1.0 else (x_train[rows], y_train[rows])
    ws = weight if search_sample < 1.0 or base_weight is not None else None
    log: list[dict[str, Any]] = []
    best: tuple[float, HistGradientBoostingClassifier | None, dict[str, Any]] = (-1.0, None, {})
    for trial in range(trials):
        params = draw_params(rng)
        started = time.perf_counter()
        model = _fit(params, xs, ys, x_valid, y_valid, seed, ws)
        seconds = time.perf_counter() - started
        ap = float(average_precision_score(y_valid, model.predict_proba(x_valid)[:, 1]))
        log.append(
            {
                "trial": trial,
                "params": params,
                "n_iter": int(model.n_iter_),
                "valid_average_precision": ap,
                "fit_seconds": round(seconds, 3),
            }
        )
        if ap > best[0]:
            best = (ap, model, params)
    _, model, params = best
    if search_sample < 1.0 or model is None:
        model = _fit(params, x_train, y_train, x_valid, y_valid, seed, base_weight)
    return SearchResult(model, params, log, search_sample)
