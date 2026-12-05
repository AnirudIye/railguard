"""The report appendix's ground-truth numbers (spec 10.7 section 11; M5 plan D11), from
rg_train.honesty.test_split_summary, which alone reads the simulator's gt_ columns. This module
may name them (G8) but reads none; the appendix prints the numbers under honesty.NOTE."""

from typing import Any

import polars as pl

from rg_train.honesty import test_split_summary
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
