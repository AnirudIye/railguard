"""Delayed and missing fraud labels (spec 3.6, 7.6)."""

from pathlib import Path

import jsonschema
import numpy as np
import polars as pl
import pytest
import yaml

from rg_common.contracts import CONTRACTS_DIR, load_schema
from rg_common.models import Label
from rg_sim.behaviour import DAY_MS
from rg_sim.config import FRAUD_TYPES, SimConfig
from rg_sim.labels import SOURCE, draw_labels
from rg_sim.world import build

DEV = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
CONFIG = SimConfig.model_validate(DEV)
START_MS = 1_798_934_400_000  # 2027-01-04T00:00:00Z


def fraud_rows(per_type: int) -> pl.DataFrame:
    types = [t for t in FRAUD_TYPES for _ in range(per_type)]
    return pl.DataFrame(
        {
            "uetr": [f"00000000-0000-4000-8000-{i:012d}" for i in range(len(types))],
            "event_ms": [START_MS + i for i in range(len(types))],
            "gt_fraud_type": types,
        }
    )


def labelled_ms(labels: pl.DataFrame) -> pl.Series:
    return (
        labels["labelled_at"]
        .str.to_datetime("%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="ms", time_zone="UTC")
        .dt.epoch("ms")
    )


def test_report_share_close_to_config_on_many_draws() -> None:
    labels = draw_labels(fraud_rows(20_000), np.random.default_rng(1), CONFIG)
    for kind in FRAUD_TYPES:
        share = labels.filter(pl.col("fraud_type") == kind).height / 20_000
        assert share == pytest.approx(CONFIG.fraud.report_prob[kind], abs=0.02)


def test_delay_median_close_to_config_and_capped() -> None:
    rows = fraud_rows(20_000)
    labels = draw_labels(rows, np.random.default_rng(2), CONFIG)
    sent = dict(zip(rows["uetr"].to_list(), rows["event_ms"].to_list(), strict=True))
    delays = labels.with_columns(
        delay_days=(labelled_ms(labels) - pl.col("uetr").replace_strict(sent)) / DAY_MS
    )
    for kind in FRAUD_TYPES:
        median = delays.filter(pl.col("fraud_type") == kind)["delay_days"].median()
        assert median == pytest.approx(CONFIG.fraud.report_delay_days_median[kind], rel=0.10)
    assert delays["delay_days"].max() <= CONFIG.fraud.report_delay_days_max  # type: ignore[operator]
    assert delays["delay_days"].min() > 0  # type: ignore[operator]


def test_sources_by_type() -> None:
    labels = draw_labels(fraud_rows(200), np.random.default_rng(3), CONFIG)
    for kind, source in labels.select("fraud_type", "source").unique().iter_rows():
        assert source == SOURCE[kind]
    assert SOURCE == {
        "ATO": "CUSTOMER_REPORT",
        "APP_SCAM": "CUSTOMER_REPORT",
        "MULE": "INVESTIGATION",
        "STRUCTURING": "INVESTIGATION",
    }


def test_labels_are_sorted_and_match_label_v1() -> None:
    labels = draw_labels(fraud_rows(50), np.random.default_rng(4), CONFIG)
    keys = labels.select("labelled_at", "uetr").rows()
    assert keys == sorted(keys)
    validator = jsonschema.Draft202012Validator(load_schema("label"))
    for row in labels.iter_rows(named=True):
        validator.validate(row)
        Label.model_validate(row)


def test_every_label_belongs_to_a_fraud_payment_in_the_run(tmp_path: Path) -> None:
    """Review Focus 4: a chain cut at the run's end leaves no orphan label."""
    raw = yaml.safe_load(yaml.safe_dump(DEV))
    raw.update({"days": 6, "seed": 7})
    raw["accounts"].update({"retail": 500, "business": 50, "new_accounts_per_day": 5})
    raw["fraud"].update({"ato_monthly_prob": 0.3, "app_scam_monthly_prob": 0.3})
    build(SimConfig.model_validate(raw), tmp_path / "w")
    payments = pl.read_parquet(tmp_path / "w" / "payments.parquet")
    labels = pl.read_parquet(tmp_path / "w" / "labels.parquet")
    assert labels.height > 0
    fraud = dict(payments.filter(pl.col("gt_is_fraud")).select("uetr", "gt_fraud_type").iter_rows())
    for uetr, kind in labels.select("uetr", "fraud_type").iter_rows():
        assert fraud[uetr] == kind
