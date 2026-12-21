"""The report's six charts (spec 10.7 section 6) as base64 PNGs, drawn from numbers the run already
has: the workbench's recomputed metrics and scores, and the suite's details. A chart whose test
produced no numbers (NA at this tier, say) is None, and the report says it wasn't drawn."""

import base64
import io
from collections.abc import Mapping
from typing import Any

import matplotlib

matplotlib.use("Agg")  # files only, never a window

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from rg_credit.dataset import quarter_of  # noqa: E402
from rg_credit.run import SMALL  # noqa: E402
from rg_wb.evidence import Evidence  # noqa: E402
from rg_wb.suite import Outcome  # noqa: E402

MODELS = ("champion", "logistic_regression", "rules_only")


def _png(fig: Figure) -> str:
    buffer = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buffer, format="png", dpi=110)
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _pr_curves(recomputed: Mapping[str, Mapping[str, Any]], role: str) -> str:
    fig, ax = plt.subplots(figsize=(7, 4))
    for name in MODELS:
        if curve := recomputed[name]["curves"]:
            ax.plot(curve["recall"], curve["precision"], label=role if name == "champion" else name)
    ax.set(title="Precision-recall on the test split", xlabel="recall", ylabel="precision")
    ax.legend()
    return _png(fig)


def _reliability(
    recomputed: Mapping[str, Mapping[str, Any]], role: str, event: str, min_rows: int
) -> str:
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot([0, 1], [0, 1], color="grey", linestyle="--", label="perfect calibration")
    for name in MODELS:
        # a bare list of bins, unlike eval.json's
        rows = [r for r in recomputed[name]["reliability"] or [] if r["n"] >= min_rows]
        if rows:
            ax.plot([r["mean_score"] for r in rows], [r["observed_rate"] for r in rows],
                    marker="o", label=role if name == "champion" else name)  # fmt: skip
    ax.set(title="Reliability (10 equal-width bins of calibrated scores)",
           xlabel="mean calibrated score", ylabel=f"observed {event} rate")  # fmt: skip
    ax.legend()
    return _png(fig)


def _score_distributions(raw: Mapping[str, Any], role: str) -> str:
    fig, ax = plt.subplots(figsize=(7, 4))
    for split in ("train", "test"):
        ax.hist(raw[split], bins=50, range=(0, 1), density=True, histtype="step", label=split)
    ax.set(title=f"{role.capitalize()} raw score, train against test", xlabel="raw score",
           ylabel="density", yscale="log")  # fmt: skip
    ax.legend()
    return _png(fig)


def _bars(values: Mapping[str, float] | None, title: str, xlabel: str) -> str | None:
    if not values:
        return None
    names = sorted(values, key=lambda n: values[n])
    fig, ax = plt.subplots(figsize=(7, 6))
    ax.barh(names, [values[n] for n in names])
    ax.set(title=title, xlabel=xlabel)
    ax.tick_params(axis="y", labelsize=8)
    return _png(fig)


def _daily_recall(daily: Mapping[int, float | None] | None, credit: bool) -> str | None:
    rates = {day: r for day, r in (daily or {}).items() if r is not None}
    if not rates:
        return None
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar([quarter_of(d) for d in rates] if credit else list(rates), list(rates.values()))
    ax.axhline(float(np.mean(list(rates.values()))), color="grey", linestyle="--", label="mean")
    title, axis = (
        ("Recall of defaults by origination quarter", "origination quarter")
        if credit
        else ("Recall of labelled fraud by test day (days without fraud left out)", "sim day")
    )
    ax.set(title=title, xlabel=axis, ylabel="recall at t_hold")
    ax.legend()
    return _png(fig)


def charts(ev: Evidence, outcomes: Mapping[str, Outcome]) -> dict[str, str | None]:
    credit = ev.domain == "credit"
    role = ev.artifacts.meta["role"] if credit else "champion"
    return {
        f"Precision-recall curves, {role} and baselines": _pr_curves(ev.recomputed, role),
        "Reliability diagram": _reliability(
            ev.recomputed, role, "default" if credit else "fraud", SMALL if credit else 1
        ),
        "Score distributions, train against test": _score_distributions(ev.raw, role),
        "CSI by feature, train against test": _bars(
            outcomes["STAB-002"].details.get("csi"), "CSI by feature", "CSI"
        ),
        f"{'Quarterly' if credit else 'Daily'} recall across the test window": _daily_recall(
            outcomes["PERF-004"].details.get("daily_recall"), credit
        ),
        "Global SHAP importance": _bars(
            outcomes["EXPL-001"].details.get("importance"),
            "Mean |SHAP| by feature, test rows",
            "mean |SHAP| (log-odds)",
        ),
    }
