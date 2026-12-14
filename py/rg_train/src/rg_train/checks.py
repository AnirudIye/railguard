"""Data checks DATA-002 to DATA-005 (spec 10.6). Each returns its problems as strings; an empty
list passes. build_dataset runs them now and the workbench (M5) reruns them on submission."""

from __future__ import annotations

from typing import TYPE_CHECKING

import polars as pl

from rg_train.labels import DAY_MS

if TYPE_CHECKING:
    from rg_train.dataset import Splits


def maturity_leaks(frame: pl.DataFrame, as_of_ms: int, maturity_days: int) -> list[str]:
    """DATA-002: no row created after T - maturity_days, except `recent` rows (labelled
    immature fraud added to train by the training rule, which are never in valid or test)."""
    cutoff = as_of_ms - maturity_days * DAY_MS
    late = frame.filter(pl.col("event_ms") > cutoff)
    if "recent" in frame.columns:
        late = late.filter(~pl.col("recent"))
    count = late.height
    return [f"DATA-002: {count} rows created after the maturity cutoff {cutoff}"] if count else []


def split_problems(frame: pl.DataFrame, splits: Splits) -> list[str]:
    """DATA-003: splits follow warm-up, don't overlap, run in time order and hold their rows."""
    ranges = {"train": splits.train, "valid": splits.valid, "test": splits.test}
    problems = []
    if (
        any(first > last for first, last in ranges.values())
        or splits.warmup_days >= splits.train[0]
        or splits.train[1] >= splits.valid[0]
        or splits.valid[1] >= splits.test[0]
    ):
        problems.append(f"DATA-003: splits overlap or are out of order: {splits}")
    for name, (first, last) in ranges.items():
        outside = frame.filter((pl.col("split") == name) & ~pl.col("day").is_between(first, last))
        if outside.height:
            problems.append(f"DATA-003: {outside.height} {name} rows outside days {first}-{last}")
    unknown = frame.filter(~pl.col("split").is_in(list(ranges))).height
    if unknown:
        problems.append(f"DATA-003: {unknown} rows have no split")
    return problems


def duplicate_uetrs(frame: pl.DataFrame) -> list[str]:
    """DATA-004: every UETR appears once."""
    repeated = frame.filter(pl.col("uetr").is_duplicated())["uetr"].n_unique()
    return [f"DATA-004: {repeated} UETRs appear more than once"] if repeated else []


def ground_truth_columns(frame: pl.DataFrame) -> list[str]:
    """DATA-005: no ground-truth column reaches training (this check names the prefix)."""
    found = [c for c in frame.columns if c.startswith("gt_")]
    return [f"DATA-005: ground-truth columns in the dataset: {found}"] if found else []
