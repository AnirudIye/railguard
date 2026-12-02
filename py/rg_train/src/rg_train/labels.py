"""Matured labels (spec 7.6 and 8.4, plan D6): what the bank knows about a payment at time T.

T = run start + as_of_day x 24h. A payment is matured when T - created_at >= maturity_days; it
counts as fraud if a label for it arrived at or before T, and as legitimate otherwise. Payments
that aren't matured are left out.
"""

import json
from pathlib import Path

import polars as pl

DAY_MS = 86_400_000
MATURITY_DAYS = 30


def epoch_ms(column: str) -> pl.Expr:
    """An ISO-8601 UTC millisecond timestamp column (2027-01-04T08:15:02.120Z) as epoch ms."""
    return (
        pl.col(column)
        .str.to_datetime("%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="ms", time_zone="UTC")
        .dt.epoch("ms")
    )


def run_start_ms(run_dir: Path) -> int:
    start = pl.Series([json.loads((run_dir / "manifest.json").read_text())["start"]])
    return int(start.str.to_datetime(time_unit="ms").dt.epoch("ms")[0])


def matured(
    payments: pl.DataFrame,
    labels: pl.DataFrame,
    start_ms: int,
    as_of_day: int,
    maturity_days: int = MATURITY_DAYS,
) -> pl.DataFrame:
    """uetr and is_fraud for the matured payments (uetr, created_at), in payment order."""
    as_of_ms = start_ms + as_of_day * DAY_MS
    known = known_by(labels, as_of_ms)
    return payments.filter(as_of_ms - epoch_ms("created_at") >= maturity_days * DAY_MS).select(
        "uetr", is_fraud=pl.col("uetr").is_in(known.implode())
    )


def known_by(labels: pl.DataFrame, as_of_ms: int) -> pl.Series:
    """UETRs whose fraud label arrived at or before as_of_ms."""
    return labels.filter(epoch_ms("labelled_at") <= as_of_ms)["uetr"]
