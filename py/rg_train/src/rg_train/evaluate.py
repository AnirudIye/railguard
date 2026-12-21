"""Out-of-time evaluation (spec 8.7, M3 plan D5): every model measured on the test split on its
own, with day-block bootstrap intervals, then written to eval.json and an HTML report.

Ranking metrics (PR-AUC, ROC-AUC) use raw scores. Log-loss, Brier, the reliability table and the
calibration line use calibrated scores. Decisions use each model's own t_hold and t_block.
"""

import base64
import io
from collections.abc import Callable
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")  # files only, never a window

import jinja2  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import numpy.typing as npt  # noqa: E402
import polars as pl  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score  # noqa: E402

from rg_train.dataset import Splits  # noqa: E402
from rg_train.scored import ScoredModel  # noqa: E402

BANNER = "Synthetic data. Portfolio project. Not a real bank model."
TEMPLATE = Path(__file__).parent / "templates" / "eval.html.j2"
RESAMPLES = 1_000
CHART_WORDS = {"event": "fraud", "other": "legitimate", "unit": "payments"}
Floats = npt.NDArray[np.float64]
Statistic = Callable[[Floats], float | None]


def sorted_ap(score: npt.ArrayLike, y: npt.ArrayLike) -> Callable[[Floats], float | None]:
    """Weighted average precision for any row weights, after one sort of the scores."""
    s = np.asarray(score, dtype=np.float64)
    labels = np.asarray(y, dtype=np.float64)
    order = np.argsort(-s, kind="stable")
    ordered = s[order]
    ends = np.flatnonzero(np.r_[ordered[1:] != ordered[:-1], True])  # last row of each tie group
    y_sorted = labels[order]

    def ap(weight: Floats) -> float | None:
        w = np.asarray(weight, dtype=np.float64)[order]
        tp = np.cumsum(w * y_sorted)[ends]
        fp = np.cumsum(w * (1 - y_sorted))[ends]
        if tp[-1] <= 0:
            return None
        flagged = tp + fp
        precision = np.divide(tp, flagged, out=np.zeros_like(tp), where=flagged > 0)
        return float(np.sum(np.diff(tp, prepend=0.0) / tp[-1] * precision))

    return ap


def weighted_average_precision(
    y: npt.ArrayLike, score: npt.ArrayLike, weight: npt.ArrayLike
) -> float | None:
    """Average precision with row weights (as sklearn's sample_weight); None without fraud."""
    return sorted_ap(score, y)(np.asarray(weight, dtype=np.float64))


def day_block_bootstrap(
    days: npt.ArrayLike, statistic: Statistic, *, resamples: int = RESAMPLES, seed: int
) -> dict[str, float | int | None]:
    """95% interval of statistic over resamples of whole days drawn with replacement. Each
    resample becomes row weights (how often the row's day was drawn); a resample where the
    statistic is undefined (None) is skipped and counted out of n_resamples_used."""
    unique, index = np.unique(np.asarray(days), return_inverse=True)
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(resamples):
        drawn = np.bincount(rng.integers(0, unique.size, size=unique.size), minlength=unique.size)
        value = statistic(drawn[index].astype(np.float64))
        if value is not None:
            values.append(value)
    if not values:
        return {"low": None, "high": None, "n_resamples_used": 0}
    low, high = np.percentile(values, [2.5, 97.5])
    return {"low": float(low), "high": float(high), "n_resamples_used": len(values)}


def calibration_line(y: npt.ArrayLike, score: npt.ArrayLike) -> tuple[float, float] | None:
    """Slope and intercept of an unpenalised logistic regression of the label on logit(score)."""
    labels = np.asarray(y)
    if np.unique(labels).size < 2:  # one class: no line to fit
        return None
    p = np.clip(np.asarray(score, dtype=np.float64), 1e-6, 1 - 1e-6)
    fit = LogisticRegression(C=np.inf).fit(np.log(p / (1 - p)).reshape(-1, 1), labels)
    return float(fit.coef_[0, 0]), float(fit.intercept_[0])


def reliability(y: Floats, score: Floats, bins: int = 10) -> dict[str, Any]:
    """Equal-width bins of the calibrated scores over [0, 1], empty bins left out. Quantile bins
    collapse here: most payments share the lowest isotonic plateau, so every decile edge ties."""
    edges = np.linspace(0.0, 1.0, bins + 1)
    which = np.clip(np.searchsorted(edges, score, side="right") - 1, 0, bins - 1)
    table = []
    for b in np.unique(which):
        rows = which == b
        table.append(
            {
                "low": float(edges[b]),
                "high": float(edges[b + 1]),
                "n": int(rows.sum()),
                "mean_score": float(score[rows].mean()),
                "observed_rate": float(y[rows].mean()),
            }
        )
    return {"bins": len(table), "table": table}


def _rates(y: Floats, cents: Floats, flagged: npt.NDArray[np.bool_]) -> dict[str, Statistic]:
    """Hold rate, recall, precision and value detection as functions of row weights."""
    f, fy, fyc = flagged.astype(np.float64), flagged * y, flagged * y * cents

    def share(top: Floats, bottom: Floats) -> Statistic:
        def stat(w: Floats) -> float | None:
            b = float(w @ bottom)
            return float(w @ top) / b if b > 0 else None

        return stat

    return {
        "hold_rate": share(f, np.ones_like(y)),
        "recall": share(fy, y),
        "precision": share(fy, f),
        "value_detection_rate": share(fyc, y * cents),
    }


def _ranked_recall(y: Floats, raw: Floats, rate: float) -> dict[str, float | None]:
    """Recall when the top `rate` of rows by raw score are held (ties at the edge included)."""
    k = max(1, round(rate * raw.size))
    edge = np.sort(raw)[::-1][k - 1]
    flagged = raw >= edge
    fraud = y.sum()
    return {
        "hold_rate": float(flagged.mean()),
        "recall": float((flagged * y).sum() / fraud) if fraud else None,
    }


def _curves(y: Floats, model: ScoredModel) -> dict[str, Any]:
    order = np.argsort(-model.raw, kind="stable")
    tp, fp = np.cumsum(y[order]), np.cumsum(1 - y[order])
    keep = np.unique(np.linspace(0, y.size - 1, min(y.size, 400)).astype(int))
    curve: dict[str, Any] = {
        "recall": (tp[keep] / max(tp[-1], 1)).tolist(),
        "precision": (tp[keep] / (tp[keep] + fp[keep])).tolist(),
    }
    if model.calibrated is not None:
        edges = np.linspace(0, 1, 51)
        curve["score_edges"] = edges.tolist()
        curve["score_fraud"] = np.histogram(model.calibrated[y == 1], edges)[0].tolist()
        curve["score_legit"] = np.histogram(model.calibrated[y == 0], edges)[0].tolist()
    return curve


def _measure(
    model: ScoredModel, y: Floats, cents: Floats, days: npt.NDArray[np.int64], rules_rate: float,
    seed: int,
) -> dict[str, Any]:  # fmt: skip
    ones = np.ones_like(y)
    both = np.unique(y).size == 2  # ROC-AUC needs fraud and legitimate rows
    ap = sorted_ap(model.raw, y)
    flagged = model.held | model.blocked
    rates = _rates(y, cents, flagged)
    at_hold: dict[str, Any] = {name: stat(ones) for name, stat in rates.items()}
    at_hold |= {"held": int(model.held.sum()), "blocked": int(model.blocked.sum())}
    for name in ("recall", "precision", "value_detection_rate"):
        at_hold[f"{name}_ci"] = day_block_bootstrap(days, rates[name], seed=seed)
    out: dict[str, Any] = {
        "kind": model.kind,
        "pr_auc": ap(ones),
        "pr_auc_ci": day_block_bootstrap(days, ap, seed=seed),
        "roc_auc": float(roc_auc_score(y, model.raw)) if both else None,
        "t_hold": model.t_hold,
        "t_block": model.t_block,
        "valid_hold_rate": model.valid_hold_rate,
        "at_t_hold": at_hold,
        "log_loss": None,
        "brier": None,
        "reliability": None,
        "calibration_slope": None,
        "calibration_intercept": None,
        "recall_at_rules_hold_rate": None,
    }
    if model.kind == "probability" and model.calibrated is not None:
        cal = model.calibrated
        line = calibration_line(y, cal)
        out |= {
            "block_case": "blocks" if model.t_block is not None else "never blocks",
            "log_loss": float(log_loss(y, cal, labels=[0, 1])),
            "brier": float(brier_score_loss(y, cal)),
            "reliability": reliability(y, cal),
            "calibration_slope": line[0] if line else None,
            "calibration_intercept": line[1] if line else None,
            "recall_at_rules_hold_rate": _ranked_recall(y, model.raw, rules_rate),
        }
    return out


def evaluate(
    test: pl.DataFrame,
    models: list[ScoredModel],
    *,
    seed: int,
    splits: Splits,
    honesty: dict[str, Any],
) -> dict[str, Any]:
    """The eval.json body: each model on the test split (uetr, day, amount_cents, is_fraud), the
    split days, and the ground-truth appendix passed in as honesty."""
    y = test["is_fraud"].to_numpy().astype(np.float64)
    cents = test["amount_cents"].to_numpy().astype(np.float64)
    days = test["day"].to_numpy()
    rules = next((m for m in models if m.kind == "binary"), None)
    rules_rate = float(rules.held.mean()) if rules is not None else 0.005
    return {
        "banner": BANNER,
        "test": {
            "rows": test.height,
            "fraud": int(y.sum()),
            "fraud_cents": int(cents @ y),
            "days": [int(days.min()), int(days.max())] if test.height else None,
        },
        "split_days": {
            "warmup": [1, splits.warmup_days],
            "train": list(splits.train),
            "valid": list(splits.valid),
            "test": list(splits.test),
            "note": f"Rows from days 1 to {splits.warmup_days} only warm up the features "
            "(warm-up): they are excluded from training, validation and test (spec 8.4).",
        },
        "bootstrap": {"resamples": RESAMPLES, "unit": "test day", "seed": seed},
        "rules_only_hold_rate": rules_rate if rules is not None else None,
        "models": {m.name: _measure(m, y, cents, days, rules_rate, seed) for m in models},
        "curves": {m.name: _curves(y, m) for m in models},
        "honesty": honesty,
    }


def _png(fig: Any) -> str:
    buffer = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buffer, format="png", dpi=110)
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _charts(evaluation: dict[str, Any], words: dict[str, str]) -> dict[str, str]:
    charts = {}
    fig, ax = plt.subplots(figsize=(7, 4))
    for name, curve in evaluation["curves"].items():
        ax.plot(curve["recall"], curve["precision"], label=name)
    ax.set(title="Precision-recall on the test split", xlabel="recall", ylabel="precision")
    ax.legend()
    charts["Precision-recall curves"] = _png(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot([0, 1], [0, 1], color="grey", linestyle="--", label="perfect calibration")
    for name, m in evaluation["models"].items():
        if m["reliability"]:
            table = m["reliability"]["table"]
            ax.plot([b["mean_score"] for b in table], [b["observed_rate"] for b in table],
                    marker="o", label=name)  # fmt: skip
    ax.set(title="Reliability (10 equal-width bins of calibrated scores)",
           xlabel="mean calibrated score", ylabel=f"observed {words['event']} rate")  # fmt: skip
    ax.legend()
    charts["Reliability diagram"] = _png(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    for name, curve in evaluation["curves"].items():
        if "score_edges" in curve:
            centres = np.diff(curve["score_edges"]) / 2 + curve["score_edges"][:-1]
            ax.step(
                centres, np.maximum(curve["score_legit"], 0.5), label=f"{name}: {words['other']}"
            )
            ax.step(
                centres, np.maximum(curve["score_fraud"], 0.5), label=f"{name}: {words['event']}"
            )
    ax.set(title="Calibrated score distribution, test split", xlabel="calibrated score",
           ylabel=words["unit"], yscale="log")  # fmt: skip
    ax.legend(fontsize=8)
    charts["Score distributions"] = _png(fig)
    return charts


def render_eval(
    evaluation: dict[str, Any],
    out_dir: Path,
    template_path: Path = TEMPLATE,
    words: dict[str, str] = CHART_WORDS,
) -> Path:
    """Write eval.html (charts embedded) into out_dir and return its path."""
    template = jinja2.Template(template_path.read_text(), autoescape=True)
    path = out_dir / "eval.html"
    path.write_text(template.render(e=evaluation, charts=_charts(evaluation, words)))
    return path
