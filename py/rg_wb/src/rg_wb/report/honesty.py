"""The report appendix's ground-truth numbers (spec 10.7 section 11; M5 plan D11), from
rg_train.honesty.test_split_summary, and the drift dry run's structuring line (M8 Task 4). This
module may read the simulator's gt_ columns (G8); everything it returns is ground truth, printed
under honesty.NOTE."""

from collections.abc import Collection
from pathlib import Path
from typing import Any

import polars as pl

from rg_train.honesty import NOTE, test_split_summary
from rg_train.labels import DAY_MS, epoch_ms, run_start_ms
from rg_wb.evidence import Evidence


def honesty_numbers(ev: Evidence) -> dict[str, Any]:
    """The test split's true fraud: how much went unreported, and each model's recall of it.
    The champion's flagged payments are Evidence.held; every blocked payment is also held,
    because t_block is never below t_hold."""
    uetrs = ev.dataset.frame.filter(pl.col("split") == "test")["uetr"]
    held = {"champion": uetrs.filter(ev.held).to_list()} | {
        name: uetrs.filter(m.held | m.blocked).to_list() for name, m in ev.baselines.items()
    }
    return test_split_summary(
        ev.run_dir, ev.artifacts.meta["label_as_of_day"], uetrs.to_list(), held
    )


def structuring_by_day(run_dir: Path, flagged: Collection[str], from_day: int) -> dict[str, Any]:
    """Ground truth for the drift dry run: STRUCTURING payments on each sim day from from_day,
    how many carry a label (whenever it arrives), and the share held or blocked (flagged)."""
    start = run_start_ms(run_dir)
    labelled = pl.read_parquet(run_dir / "labels.parquet", columns=["uetr"])["uetr"]
    days = (
        pl.scan_parquet(run_dir / "payments.parquet")
        .filter(pl.col("gt_fraud_type") == "STRUCTURING")
        .select("uetr", day=(epoch_ms("created_at") - start) // DAY_MS + 1)
        .filter(pl.col("day") >= from_day)
        .collect()
        .with_columns(
            labelled=pl.col("uetr").is_in(labelled.implode()),
            held=pl.col("uetr").is_in(pl.Series(list(flagged), dtype=pl.String).implode()),
        )
        .group_by("day")
        .agg(payments=pl.len(), labelled=pl.col("labelled").sum(), held=pl.col("held").sum())
        .sort("day")
    )
    n = int(days["payments"].sum())
    return {
        "note": NOTE,
        "by_day": days.to_dicts(),
        "payments": n,
        "labelled": int(days["labelled"].sum()),
        "recall": int(days["held"].sum()) / n if n else None,
    }


def structuring_recall(
    run_dir: Path, decisions: pl.DataFrame, days: tuple[int, int]
) -> dict[str, Any]:
    """Ground truth for the drift demo's honesty appendix: the share of STRUCTURING payments on
    sim days days[0] to days[1] that `decisions` (uetr, decision) held or blocked."""
    flagged = decisions.filter(pl.col("decision") != "ALLOW")["uetr"].to_list()
    rows = [
        r for r in structuring_by_day(run_dir, flagged, days[0])["by_day"] if r["day"] <= days[1]
    ]
    n, held = sum(r["payments"] for r in rows), sum(r["held"] for r in rows)
    return {
        "note": NOTE,
        "days": list(days),
        "payments": n,
        "held": held,
        "recall": held / n if n else None,
    }
