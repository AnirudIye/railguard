"""The workbench's own point metrics (spec 10.5, M5 plan D7), written on sklearn.metrics and numpy
to the definitions rg_train.evaluate documents, and the comparison with the developer's eval.json.

Only the bootstrap is shared: day_block_bootstrap with sorted_ap, so the intervals come from the
same day resamples as the developer's.
"""

from typing import Any

import numpy as np
import numpy.typing as npt
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    log_loss,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)

from rg_train.evaluate import day_block_bootstrap, sorted_ap

Floats = npt.NDArray[np.float64]
COMPARED = (
    "pr_auc", "pr_auc_ci.low", "pr_auc_ci.high", "roc_auc", "log_loss", "brier",
    "calibration_slope", "calibration_intercept", "at_t_hold.hold_rate", "at_t_hold.recall",
    "at_t_hold.precision", "at_t_hold.value_detection_rate", "recall_at_rules_hold_rate.recall",
)  # fmt: skip
CURVE_POINTS = 400


def _defined(value: float) -> float | None:
    """sklearn's zero_division=nan as None, the way eval.json writes an undefined rate."""
    return None if np.isnan(value) else float(value)


def _reliability(y: Floats, calibrated: Floats, bins: int = 10) -> list[dict[str, float]]:
    """Equal-width bins over [0, 1], each [low, high) but the last [low, 1]; empty bins left out."""
    edges = np.linspace(0.0, 1.0, bins + 1)
    n = np.histogram(calibrated, edges)[0]
    scores = np.histogram(calibrated, edges, weights=calibrated)[0]
    fraud = np.histogram(calibrated, edges, weights=y)[0]
    return [
        {"low": float(edges[b]), "high": float(edges[b + 1]), "n": int(n[b]),
         "mean_score": float(scores[b] / n[b]), "observed_rate": float(fraud[b] / n[b])}
        for b in np.flatnonzero(n)
    ]  # fmt: skip


def _pr_curve(y: Floats, score: Floats) -> dict[str, list[float]] | None:
    """Precision against recall, thinned to at most CURVE_POINTS points, for the charts."""
    if not y.sum():
        return None
    precision, recall, _ = precision_recall_curve(y, score)
    keep = np.unique(np.linspace(0, recall.size - 1, CURVE_POINTS).astype(int))
    return {"precision": precision[keep].tolist(), "recall": recall[keep].tolist()}


def model_metrics(
    y: Floats,
    cents: Floats,
    days: npt.NDArray[np.int64],
    score: Floats,
    *,
    calibrated: Floats | None,
    t_hold: float,
    t_block: float | None,
    rules_hold_rate: float,
    seed: int,
) -> dict[str, Any]:
    """One model on the test split, keyed by COMPARED path, plus reliability and curves.

    score ranks (PR-AUC, ROC-AUC, recall at the rules-only hold rate). calibrated feeds log-loss,
    Brier, the calibration line and the decision: a row is flagged when its calibrated score is
    >= t_hold or >= t_block. A binary model passes calibrated=None and t_hold=1, so its 0/1 score
    decides and every calibrated metric is None."""
    decided = score if calibrated is None else calibrated
    flagged = decided >= t_hold
    if t_block is not None:
        flagged |= decided >= t_block
    ci = day_block_bootstrap(days, sorted_ap(score, y), seed=seed)
    out: dict[str, Any] = {
        "pr_auc": float(average_precision_score(y, score)) if y.sum() else None,
        "pr_auc_ci.low": ci["low"],
        "pr_auc_ci.high": ci["high"],
        "roc_auc": float(roc_auc_score(y, score)) if 0 < y.sum() < y.size else None,
        "at_t_hold.hold_rate": float(flagged.mean()),
        "at_t_hold.recall": _defined(recall_score(y, flagged, zero_division=np.nan)),
        "at_t_hold.precision": _defined(precision_score(y, flagged, zero_division=np.nan)),
        "at_t_hold.value_detection_rate": _defined(
            recall_score(y, flagged, sample_weight=cents, zero_division=np.nan)
        ),
        "log_loss": None,
        "brier": None,
        "calibration_slope": None,
        "calibration_intercept": None,
        "recall_at_rules_hold_rate.recall": None,
        "reliability": None,
        "curves": _pr_curve(y, score),
    }
    if calibrated is None:
        return out
    # Held: the top round(rate * n) raw scores, every row tied with the last one included.
    k = max(1, round(rules_hold_rate * score.size))
    edge = np.sort(score)[-k]
    out |= {
        "log_loss": float(log_loss(y, calibrated, labels=[0, 1])),
        "brier": float(brier_score_loss(y, calibrated)),
        "recall_at_rules_hold_rate.recall": _defined(
            recall_score(y, score >= edge, zero_division=np.nan)
        ),
        "reliability": _reliability(y, calibrated),
    }
    if 0 < y.sum() < y.size:
        # Unpenalised logistic regression of the label on logit(calibrated), clipped at 1e-6.
        p = np.clip(calibrated, 1e-6, 1 - 1e-6)
        line = LogisticRegression(C=np.inf).fit(np.log(p / (1 - p)).reshape(-1, 1), y)
        out["calibration_slope"] = float(line.coef_[0, 0])
        out["calibration_intercept"] = float(line.intercept_[0])
    return out


def _at(node: Any, path: str) -> Any:
    for step in path.split("."):
        node = node.get(step) if isinstance(node, dict) else None
    return node


def compare(developer: Any, recomputed: dict[str, Any], tol: float) -> list[str]:
    """Each COMPARED path where the two differ by more than tol, as "model.path: developer vs
    recomputed". A missing value on either side, or a developer side that isn't an object at
    some level, reads as None. Two Nones agree; None against a number, or a value that isn't a
    number (true and false aren't), doesn't."""
    out = []
    for name, ours in recomputed.items():
        for path in COMPARED:
            theirs, mine = _at(developer, f"{name}.{path}"), ours.get(path)
            if theirs is None and mine is None:
                continue
            numbers = all(
                isinstance(v, int | float) and not isinstance(v, bool) for v in (theirs, mine)
            )
            if not (numbers and abs(theirs - mine) <= tol):
                out.append(f"{name}.{path}: {theirs} vs {mine}")
    return out
