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

from rg_credit.run import ROLES, SMALL, kind_of  # noqa: E402
from rg_wb.evidence import Evidence  # noqa: E402
from rg_wb.suite import Outcome  # noqa: E402

MODELS = ("champion", "logistic_regression", "rules_only")


def _png(fig: Figure) -> str:
    buffer = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buffer, format="png", dpi=110)
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _pr_curves(recomputed: Mapping[str, Mapping[str, Any]], role: str, credit: bool) -> str:
    fig, ax = plt.subplots(figsize=(7, 4))
    for name in MODELS:
        if curve := recomputed[name]["curves"]:
            # scikit-learn ends every curve at recall 0, precision 1. With defaults this rare, that
            # made-up point would flatten the rest of the chart.
            points = [
                p
                for p in zip(curve["recall"], curve["precision"], strict=True)
                if p[0] or not credit
            ]
            ax.plot(*zip(*points, strict=True), label=role if name == "champion" else name)
    ax.set(title="Precision-recall on the test split", xlabel="recall", ylabel="precision")
    ax.legend()
    return _png(fig)


def _reliability(recomputed: Mapping[str, Mapping[str, Any]]) -> str:
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot([0, 1], [0, 1], color="grey", linestyle="--", label="perfect calibration")
    for name in MODELS:
        if rows := recomputed[name]["reliability"]:  # a bare list of bins, unlike eval.json's
            ax.plot([r["mean_score"] for r in rows], [r["observed_rate"] for r in rows],
                    marker="o", label=name)  # fmt: skip
    ax.set(title="Reliability (10 equal-width bins of calibrated scores)",
           xlabel="mean calibrated score", ylabel="observed fraud rate")  # fmt: skip
    ax.legend()
    return _png(fig)


def _credit_reliability(ev: Evidence, role: str) -> str:
    """By tenths of the loans, because every calibrated score falls in the first of ten equal-width
    bins. Loans that share a score stay together. A group with 1 to 9 defaults isn't drawn: its rate
    would show the count."""
    y = ev.dataset.matrix("test")[1]
    fig, ax = plt.subplots(figsize=(7, 4))
    top = 0.0
    scores = {
        role: ev.calibrated,
        "logistic_regression": ev.baselines["logistic_regression"].calibrated,
    }
    for name, score in scores.items():
        assert score is not None  # both give probabilities
        group = np.searchsorted(np.unique(np.quantile(score, np.linspace(0, 1, 11)[1:-1])), score)
        rows = [group == g for g in np.unique(group)]
        points = [(score[r].mean(), y[r].mean()) for r in rows if not 0 < y[r].sum() < SMALL]
        ax.plot(*zip(*points, strict=True), marker="o", label=name)
        top = max(top, *(max(p) for p in points))
    ax.plot([0, top], [0, top], color="grey", linestyle="--", label="perfect calibration")
    ax.set(title="Reliability (tenths of the test loans by score; under 10 defaults left out)",
           xlabel="mean calibrated score", ylabel="observed default rate")  # fmt: skip
    ax.legend()
    return _png(fig)


def _score_distributions(raw: Mapping[str, Any], role: str, credit: bool) -> str:
    fig, ax = plt.subplots(figsize=(7, 4))
    if credit:
        edges = np.linspace(0, max(raw[s].max() for s in ("train", "test")), 31)
        for split in ("train", "test"):
            n = np.histogram(raw[split], edges)[0]
            ax.stairs(np.where(n < SMALL, np.nan, n / len(raw[split])), edges, label=split)
    else:
        for split in ("train", "test"):
            ax.hist(raw[split], bins=50, range=(0, 1), density=True, histtype="step", label=split)
    ax.set(title=f"{role.capitalize()} raw score, train against test", xlabel="raw score",
           ylabel="share of loans" if credit else "density", yscale="log")  # fmt: skip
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


def _recall_bars(daily: Mapping[Any, float | None] | None, credit: bool) -> str | None:
    rates = {day: r for day, r in (daily or {}).items() if r is not None}
    if not rates:
        return None
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(list(rates), list(rates.values()))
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
    role = ROLES[kind_of(ev.artifacts.model)] if credit else "champion"
    period = "quarterly" if credit else "daily"
    return {
        f"Precision-recall curves, {role} and baselines": _pr_curves(ev.recomputed, role, credit),
        "Reliability diagram": (
            _credit_reliability(ev, role) if credit else _reliability(ev.recomputed)
        ),
        "Score distributions, train against test": _score_distributions(ev.raw, role, credit),
        "CSI by feature, train against test": _bars(
            outcomes["STAB-002"].details.get("csi"), "CSI by feature", "CSI"
        ),
        f"{period.capitalize()} recall across the test window": _recall_bars(
            outcomes["PERF-004"].details.get(f"{period}_recall"), credit
        ),
        "Global SHAP importance": _bars(
            outcomes["EXPL-001"].details.get("importance"),
            "Mean |SHAP| by feature, test rows",
            "mean |SHAP| (log-odds)",
        ),
    }
