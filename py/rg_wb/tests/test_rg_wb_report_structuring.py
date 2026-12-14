"""The drift dry run's ground-truth structuring line (M8 Task 4)."""

from pathlib import Path

import polars as pl
import yaml

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.config import SimConfig
from rg_sim.world import build
from rg_wb.report.honesty import structuring_by_day


def test_structuring_by_day_counts_and_recall(tmp_path: Path) -> None:
    raw = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
    raw.update({"seed": 41, "days": 12})
    raw["accounts"].update({"retail": 400, "business": 40, "new_accounts_per_day": 15})
    raw["fraud"].update({"ato_monthly_prob": 0.3, "app_scam_monthly_prob": 0.3, "mule_rings": 6})
    raw["drift"].update({"enabled": True, "start_day": 6, "extra_proceeds_per_day": 2.0})
    build(SimConfig.model_validate(raw), tmp_path)
    everything = pl.read_parquet(tmp_path / "payments.parquet", columns=["uetr"])["uetr"].to_list()

    none = structuring_by_day(tmp_path, [], from_day=1)
    assert none["payments"] > 0 and none["recall"] == 0.0
    assert min(row["day"] for row in none["by_day"]) >= 6
    assert 0 < none["labelled"] < none["payments"]
    assert structuring_by_day(tmp_path, everything, from_day=1)["recall"] == 1.0
    assert structuring_by_day(tmp_path, [], from_day=13)["payments"] == 0
