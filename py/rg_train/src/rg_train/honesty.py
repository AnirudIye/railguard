"""The honesty numbers: the baseline measured against ground truth, which a real bank never has.

The only rg_train module allowed to read gt_ columns (G8). Its output is printed apart from the
baseline and labelled as ground truth, so nobody mistakes it for a measurable result.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import polars as pl

from rg_train.labels import MATURITY_DAYS, matured, run_start_ms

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
