"""Structuring drift strength (spec 7.7, M8 A1): drift.extra_proceeds_per_day, batches of old
mule proceeds pushed through the structuring rings each day from start_day."""

import json
from pathlib import Path

import polars as pl
import yaml

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.config import SimConfig
from rg_sim.world import build

START_DAY = 6
# This world before the knob existed (measured at commit de6d5ce): 60 STRUCTURING payments,
# and these file and config hashes. The default must reproduce it exactly.
TODAYS_COUNT = 60
TODAYS_FILES = {
    "accounts.parquet": "92ec30e69b37b8dfb1f7b10d4812a46d9dec214c3f9bbafbcbeb24dcf69e3f34",
    "labels.parquet": "109bba2b8f5d9306d7b546e582a745392c34bc9126d5c4c9e101d05d4500b46a",
    "payments.parquet": "cdca4239eba328ad40a9e2b506f7f9bfb9249b191a7956a4ffe8a0d772a6e659",
}
TODAYS_CONFIG_SHA = "22c7d1892655e8c00ada55c73fc66a7a8762d0e76c3bc6bbb6be394bc057c3ef"


def small_config(**drift: float) -> SimConfig:
    raw = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
    raw.update({"seed": 41, "days": 12})
    raw["accounts"].update({"retail": 400, "business": 40, "new_accounts_per_day": 15})
    raw["fraud"].update({"ato_monthly_prob": 0.3, "app_scam_monthly_prob": 0.3, "mule_rings": 6})
    raw["drift"].update({"enabled": True, "start_day": START_DAY, **drift})
    return SimConfig.model_validate(raw)


def structuring(out: Path) -> pl.DataFrame:
    return pl.read_parquet(
        out / "payments.parquet", columns=["created_at", "amount_cents", "gt_fraud_type"]
    ).filter(pl.col("gt_fraud_type") == "STRUCTURING")


def test_drift_strength_scales_structuring(tmp_path: Path) -> None:
    counts = []
    for strength in (0.0, 2.0, 6.0):
        out = tmp_path / f"s{strength}"
        manifest = build(small_config(extra_proceeds_per_day=strength), out)
        counts.append(structuring(out).height)
        if strength == 0.0:
            assert manifest["files"] == TODAYS_FILES
            assert manifest["config_sha256"] == TODAYS_CONFIG_SHA
    assert counts[0] == TODAYS_COUNT
    assert counts[0] < counts[1] < counts[2]


def test_extra_proceeds_stay_under_the_threshold_and_start_on_start_day(tmp_path: Path) -> None:
    manifest = build(small_config(extra_proceeds_per_day=4.0), tmp_path / "w")
    pieces = structuring(tmp_path / "w")
    assert pieces["amount_cents"].is_between(450_000, 495_000).all()
    first = pieces["created_at"].min()
    assert isinstance(first, str) and first >= f"2027-01-{3 + START_DAY:02d}"
    assert manifest["fraud"]["incidents_by_type"]["STRUCTURING"] > 0
    saved = json.loads((tmp_path / "w" / "config.json").read_text())
    assert saved["drift"]["extra_proceeds_per_day"] == 4.0


def test_default_world_omits_the_knob_from_its_config(tmp_path: Path) -> None:
    build(small_config(), tmp_path / "w")
    saved = json.loads((tmp_path / "w" / "config.json").read_text())
    assert "extra_proceeds_per_day" not in saved["drift"]
