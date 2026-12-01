"""rg-sim generate: build a synthetic world into a run folder (spec 7.1-7.4). Synthetic only."""

from pathlib import Path
from typing import Any

from rg_sim.config import SimConfig
from rg_sim.world import GROUND_TRUTH_COLUMNS, PAYMENT_EVENT_COLUMNS, build

__all__ = ["GROUND_TRUTH_COLUMNS", "PAYMENT_EVENT_COLUMNS", "generate"]


def generate(config: SimConfig, out_dir: Path) -> dict[str, Any]:
    """Write accounts.parquet, payments.parquet and manifest.json to out_dir; return the manifest.

    The same config always produces byte-identical files (spec 7: determinism).
    """
    return build(config, out_dir)
