"""Fraud labels (spec 3.6, 7.6): reported days later, and some never.

A bank learns a payment was fraud from a customer report or an investigation, often weeks
later, and some fraud is never reported. Each fraud payment is reported with probability
report_prob[type]; if reported, its label arrives after a lognormal delay with the configured
median (sigma 0.6), capped at report_delay_days_max. Labels after the run's last day are kept:
the bank keeps learning about old fraud. Unreported fraud never gets a label.
"""

import numpy as np
import polars as pl

from rg_sim.behaviour import DAY_MS
from rg_sim.config import SimConfig

DELAY_SIGMA = 0.6
SOURCE = {
    "ATO": "CUSTOMER_REPORT",
    "APP_SCAM": "CUSTOMER_REPORT",
    "MULE": "INVESTIGATION",
    "STRUCTURING": "INVESTIGATION",
}
LABEL_COLUMNS = ["uetr", "is_fraud", "fraud_type", "labelled_at", "source"]
LABEL_SCHEMA = {
    "uetr": pl.String,
    "is_fraud": pl.Boolean,
    "fraud_type": pl.String,
    "labelled_at": pl.String,
    "source": pl.String,
}


def draw_labels(fraud: pl.DataFrame, rng: np.random.Generator, config: SimConfig) -> pl.DataFrame:
    """Labels for fraud payments (columns uetr, event_ms, gt_fraud_type), sorted by time then UETR.

    Draws for every row, reported or not, so the random stream doesn't depend on the outcome.
    """
    kinds = fraud["gt_fraud_type"].to_list()
    reported = rng.random(len(kinds)) < np.array([config.fraud.report_prob[k] for k in kinds])
    median = np.array([config.fraud.report_delay_days_median[k] for k in kinds], dtype=float)
    delay_days = np.minimum(
        rng.lognormal(np.log(median), DELAY_SIGMA), config.fraud.report_delay_days_max
    )
    labelled_ms = fraud["event_ms"].to_numpy() + np.rint(delay_days * DAY_MS).astype(np.int64)
    if not len(kinds):
        return pl.DataFrame(schema=LABEL_SCHEMA)
    return (
        fraud.with_columns(_ms=pl.Series(labelled_ms), _reported=pl.Series(reported))
        .filter(pl.col("_reported"))
        .select(
            pl.col("uetr"),
            is_fraud=pl.lit(True),
            fraud_type=pl.col("gt_fraud_type"),
            labelled_at=pl.from_epoch("_ms", time_unit="ms").dt.strftime("%Y-%m-%dT%H:%M:%S%.3fZ"),
            source=pl.col("gt_fraud_type").replace_strict(SOURCE, return_dtype=pl.String),
        )
        .sort("labelled_at", "uetr")
    )
