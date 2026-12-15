"""Tier 1 daily metrics (§11.2): pure, frames in and a dict out. A rate with an empty denominator
is None with its reason in "na", never 0."""

import math
from typing import Any

import numpy as np
import polars as pl

from rg_common.drift import psi_from_shares, shares

# §11.2: the 7-day window ending 7 days before the closed day: (13, 7) days back.
EARLY_RECALL_WINDOW = (13, 7)


def early_recall_days(sim_day: int) -> tuple[int, int]:
    """First and last sim day of the early-recall window for a closed day, inclusive."""
    return sim_day - EARLY_RECALL_WINDOW[0], sim_day - EARLY_RECALL_WINDOW[1]


def select_window(frame: pl.DataFrame, sim_day: int) -> pl.DataFrame:
    lo, hi = early_recall_days(sim_day)
    return frame.filter(pl.col("sim_day").is_between(lo, hi))


def labels_known_by(labels: pl.DataFrame, sim_day: int) -> pl.DataFrame:
    return labels.filter(pl.col("label_sim_day") <= sim_day)


def _psi(values: np.ndarray, ref: dict[str, Any], floor: float) -> float | None:
    v = psi_from_shares(
        np.asarray(ref["expected"], dtype=float),
        shares(
            values, np.asarray(ref["edges"], dtype=float)
        ),  # the reference's edges, never the day's
        floor,
    )
    return None if math.isnan(v) else v


def _recall(df: pl.DataFrame, labels: pl.DataFrame) -> tuple[int, int, int]:
    """(labelled frauds, held among them, held rows) for payments in df."""
    held = df.filter(pl.col("decision") != "ALLOW")
    fraud = labels.filter(pl.col("is_fraud")).select("uetr")
    return (
        df.join(fraud, on="uetr", how="semi").height,
        held.join(fraud, on="uetr", how="semi").height,
        held.height,
    )


def day_metrics(
    decisions: pl.DataFrame,
    window: pl.DataFrame,
    matured: pl.DataFrame,
    labels: pl.DataFrame,
    dlq_count: int,
    duplicates: int,
    reference: dict[str, Any],
    t_hold: float,  # noqa: ARG001 - decisions are already thresholded; kept for the caller's contract
    feature_names: list[str],
) -> dict[str, Any]:
    na: dict[str, str] = {}
    volume = decisions.height
    floor = reference["floor"]

    score_psi = None
    scores = decisions["score"].drop_nulls().to_numpy().astype(float)
    if scores.size == 0:
        na["score_psi"] = "no scored decisions"
    else:
        score_psi = _psi(scores, reference["score"], floor)

    csi: dict[str, float] = {}
    if volume == 0:
        na["csi"] = "no decisions"
    else:
        x = np.array(decisions["features"].to_list(), dtype=float)
        for i, name in enumerate(feature_names):
            v = _psi(x[:, i], reference["features"][name], floor)
            if v is None:
                na[f"csi.{name}"] = "no values"
            else:
                csi[name] = v

    hold_rate = None
    if volume == 0:
        na["hold_rate"] = "no decisions"
    else:
        hold_rate = decisions.filter(pl.col("decision") != "ALLOW").height / volume

    early_labels, held_frauds, _ = _recall(window, labels)
    frauds = early_labels
    early_recall = held_frauds / frauds if frauds else None
    if early_recall is None:
        na["early_recall"] = "no labelled frauds in the window"

    frauds, held_frauds, held = _recall(matured, labels)
    matured_recall = held_frauds / frauds if frauds else None
    if matured_recall is None:
        na["matured_recall"] = "no labelled frauds among matured payments"
    matured_precision = held_frauds / held if held else None
    if matured_precision is None:
        na["matured_precision"] = "no held matured payments"

    total = volume + dlq_count
    dlq_rate = dlq_count / total if total else None
    if dlq_rate is None:
        na["dlq_rate"] = "no volume and no DLQ records"

    return {
        "volume": volume,
        "score_psi": score_psi,
        "csi": csi,
        "hold_rate": hold_rate,
        "early_recall": early_recall,
        "early_recall_labels": early_labels,
        "matured_recall": matured_recall,
        "matured_precision": matured_precision,
        "dlq_count": dlq_count,
        "dlq_rate": dlq_rate,
        "duplicates": duplicates,
        "na": na,
    }
