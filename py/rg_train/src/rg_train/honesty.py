"""The honesty numbers: the baseline measured against ground truth, which a real bank never has.

The only rg_train module allowed to read gt_ columns (G8). Its output is printed apart from the
baseline and labelled as ground truth, so nobody mistakes it for a measurable result.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import polars as pl

from rg_train.labels import DAY_MS, MATURITY_DAYS, known_by, matured, run_start_ms

NOTE = "ground truth: information a real bank would not have"


def ground_truth_summary(
    run_dir: Path, as_of_day: int, uetrs_held: Sequence[str], maturity_days: int = MATURITY_DAYS
) -> dict[str, Any]:
    """Over matured payments: true fraud, how much of it is still unreported at T, and the recall
    of the held payments against it, overall and by fraud type."""
    payments = pl.read_parquet(
        run_dir / "payments.parquet",
        columns=["uetr", "created_at", "amount_cents", "gt_is_fraud", "gt_fraud_type"],
    )
    labels = pl.read_parquet(run_dir / "labels.parquet")
    fraud = (
        matured(payments, labels, run_start_ms(run_dir), as_of_day, maturity_days)
        .join(payments, on="uetr")
        .filter("gt_is_fraud")
        .with_columns(held=pl.col("uetr").is_in(pl.Series(uetrs_held, dtype=pl.String).implode()))
    )
    by_type = (
        fraud.group_by("gt_fraud_type")
        .agg(
            payments=pl.len(),
            unreported_share=(~pl.col("is_fraud")).mean(),
            recall=pl.col("held").mean(),
        )
        .sort("gt_fraud_type")
    )
    held_cents = int(fraud.filter("held")["amount_cents"].sum())
    return {
        "note": NOTE,
        "n_fraud": fraud.height,
        "unreported_share": (~fraud["is_fraud"]).mean() if fraud.height else None,
        "recall": fraud["held"].mean() if fraud.height else None,
        "value_detection_rate": (
            held_cents / int(fraud["amount_cents"].sum()) if fraud.height else None
        ),
        "by_type": {row.pop("gt_fraud_type"): row for row in by_type.to_dicts()},
    }


def test_split_summary(
    run_dir: Path, as_of_day: int, test_uetrs: Sequence[str], held: Mapping[str, Sequence[str]]
) -> dict[str, Any]:
    """Over the test split's true fraud: the share never reported (no label at all), the share
    not reported by T, and each model's recall and value detection against ground truth. held
    maps a model name to the UETRs it held or blocked."""
    as_of_ms = run_start_ms(run_dir) + as_of_day * DAY_MS
    labels = pl.read_parquet(run_dir / "labels.parquet", columns=["uetr", "labelled_at"])
    fraud = (
        pl.scan_parquet(run_dir / "payments.parquet")
        .select("uetr", "amount_cents", "gt_is_fraud", "gt_fraud_type")
        .filter(pl.col("gt_is_fraud") & pl.col("uetr").is_in(pl.Series(test_uetrs).implode()))
        .collect()
        .with_columns(
            never=~pl.col("uetr").is_in(labels["uetr"].implode()),
            late=~pl.col("uetr").is_in(known_by(labels, as_of_ms).implode()),
        )
    )
    total_cents = int(fraud["amount_cents"].sum())

    def caught(uetrs: Sequence[str]) -> dict[str, float | None]:
        hit = fraud.filter(pl.col("uetr").is_in(pl.Series(uetrs, dtype=pl.String).implode()))
        return {
            "recall": hit.height / fraud.height if fraud.height else None,
            "value_detection_rate": int(hit["amount_cents"].sum()) / total_cents
            if total_cents
            else None,
        }

    by_type = (
        fraud.group_by("gt_fraud_type")
        .agg(
            payments=pl.len(),
            never_reported_share=pl.col("never").mean(),
            not_reported_by_t_share=pl.col("late").mean(),
        )
        .sort("gt_fraud_type")
    )
    return {
        "note": NOTE,
        "n_fraud": fraud.height,
        "never_reported_share": fraud["never"].mean() if fraud.height else None,
        "not_reported_by_t_share": fraud["late"].mean() if fraud.height else None,
        "models": {name: caught(uetrs) for name, uetrs in held.items()},
        "by_type": {row.pop("gt_fraud_type"): row for row in by_type.to_dicts()},
    }
