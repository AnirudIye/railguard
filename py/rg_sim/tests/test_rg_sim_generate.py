"""rg-sim generate: the M1 minimal world (spec 7.1-7.4, 14 M1)."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jsonschema
import polars as pl
import pytest
import yaml

from rg_common.contracts import CONTRACTS_DIR, load_schema
from rg_sim.config import SimConfig, load_config
from rg_sim.generate import PAYMENT_EVENT_COLUMNS, generate

SMALL = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
SMALL.update({"seed": 7, "days": 2})
SMALL["accounts"].update({"retail": 200, "business": 20, "new_accounts_per_day": 1})


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    out = tmp_path_factory.mktemp("runs") / "small"
    manifest = generate(SimConfig.model_validate(SMALL), out)
    return out, manifest


def _payments(out: Path) -> pl.DataFrame:
    return pl.read_parquet(out / "payments.parquet")


def test_same_seed_gives_identical_file_hashes(tmp_path: Path) -> None:
    a = generate(SimConfig.model_validate(SMALL), tmp_path / "a")
    b = generate(SimConfig.model_validate(SMALL), tmp_path / "b")
    assert a["files"] == b["files"]
    assert a["counts"]["payments"] > 0


def test_payments_validate_against_payment_event_schema(run: tuple[Path, Any]) -> None:
    validator = jsonschema.Draft202012Validator(load_schema("payment_event"))
    for row in _payments(run[0]).select(PAYMENT_EVENT_COLUMNS).iter_rows(named=True):
        validator.validate(row)


def test_payments_sorted_by_created_at_then_uetr(run: tuple[Path, Any]) -> None:
    keys = _payments(run[0]).select("created_at", "uetr").rows()
    assert keys == sorted(keys)


def test_uetrs_unique_and_v4(run: tuple[Path, Any]) -> None:
    uetrs = _payments(run[0])["uetr"].to_list()
    assert len(set(uetrs)) == len(uetrs)
    assert all(uuid.UUID(u).version == 4 for u in uetrs)


def test_amounts_are_positive_integer_cents(run: tuple[Path, Any]) -> None:
    amounts = _payments(run[0])["amount_cents"]
    assert amounts.dtype == pl.Int64
    assert amounts.min() >= 100  # type: ignore[operator]


def test_events_fall_inside_configured_days(run: tuple[Path, Any]) -> None:
    start = datetime(2027, 1, 4, tzinfo=UTC)
    end = start + timedelta(days=2)
    for text in _payments(run[0])["created_at"]:
        assert start <= datetime.fromisoformat(text) < end


def test_no_payment_to_self_and_ground_truth_is_clean(run: tuple[Path, Any]) -> None:
    df = _payments(run[0])
    assert (df["debtor_account"] != df["creditor_account"]).all()
    assert not df["gt_is_fraud"].any()


def test_manifest_lists_sha256_of_every_output(run: tuple[Path, dict[str, Any]]) -> None:
    out, manifest = run
    on_disk = json.loads((out / "manifest.json").read_text())
    assert on_disk == manifest
    assert set(manifest["files"]) == {"accounts.parquet", "labels.parquet", "payments.parquet"}
    assert manifest["run_id"] == "small"
    assert manifest["counts"]["payments"] == _payments(out).height


def test_dev_world_has_large_one_offs_at_their_share(tmp_path: Path) -> None:
    """Spec 7.3 'occasional one-off payments': about 0.3% of retail discretionary payments."""
    config = load_config(CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml")
    generate(config, tmp_path / "dev")
    kinds = pl.read_parquet(tmp_path / "dev" / "payments.parquet", columns=["gt_payment_type"])
    counts = dict(kinds.group_by("gt_payment_type").len().iter_rows())
    discretionary = counts["P2P"] + counts["PURCHASE"] + counts["ONE_OFF"]
    assert counts["ONE_OFF"] / discretionary == pytest.approx(0.003, rel=0.3)


def _fraud_config(seed: int) -> SimConfig:
    raw = yaml.safe_load(yaml.safe_dump(SMALL))
    raw.update({"seed": seed, "days": 8})
    raw["accounts"].update({"retail": 300, "business": 30, "new_accounts_per_day": 3})
    raw["fraud"].update({"ato_monthly_prob": 0.3, "app_scam_monthly_prob": 0.3})
    return SimConfig.model_validate(raw)


def test_same_seed_gives_identical_files_including_labels(tmp_path: Path) -> None:
    a = generate(_fraud_config(5), tmp_path / "a")
    b = generate(_fraud_config(5), tmp_path / "b")
    assert a["files"] == b["files"]
    assert set(a["files"]) == {"accounts.parquet", "labels.parquet", "payments.parquet"}
    assert a["counts"]["labels"] > 0


def test_different_seed_gives_different_payments(tmp_path: Path) -> None:
    a = generate(_fraud_config(5), tmp_path / "a")
    b = generate(_fraud_config(6), tmp_path / "b")
    assert a["files"]["payments.parquet"] != b["files"]["payments.parquet"]


def test_manifest_fraud_counts_match_payments_and_labels(tmp_path: Path) -> None:
    manifest = generate(_fraud_config(5), tmp_path / "w")
    payments = pl.read_parquet(tmp_path / "w" / "payments.parquet")
    labels = pl.read_parquet(tmp_path / "w" / "labels.parquet")
    fraud = manifest["fraud"]
    by_type = dict(
        payments.filter(pl.col("gt_is_fraud")).group_by("gt_fraud_type").len().iter_rows()
    )
    assert fraud["payments_by_type"] == by_type
    reported = dict(labels.group_by("fraud_type").len().iter_rows())
    for kind, count in by_type.items():
        assert fraud["reported_share_by_type"][kind] == pytest.approx(reported.get(kind, 0) / count)
    assert (
        fraud["incidents_by_type"]["ATO"]
        >= payments.filter(pl.col("gt_fraud_type") == "ATO")["gt_scenario_id"].n_unique()
    )
    assert manifest["counts"]["accounts_by_type"] == {"retail": 300 + 3 * 8, "business": 30}
    assert manifest["mule_rings"]["count"] == len(manifest["mule_rings"]["sizes"])
    assert "generation_seconds" in manifest["timing"]
