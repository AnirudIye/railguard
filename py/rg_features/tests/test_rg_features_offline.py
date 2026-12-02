"""Offline (polars) features against the reference (spec 8.2, 8.3; M3 plan D1)."""

import sys
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings

from rg_common.contracts import CONTRACTS_DIR
from rg_common.features import load_feature_spec
from rg_features.offline import offline_features, read_inputs, run_features
from rg_features.reference import reference_features
from rg_sim.config import load_config
from rg_sim.world import build

sys.path.insert(0, str(Path(__file__).parent))  # reuse the reference test's stream strategy
from test_rg_features_reference import payment, streams  # noqa: E402

NAMES = load_feature_spec().names
INTEGER_FEATURES = {
    "is_round_amount", "hour_local", "is_night", "cross_institution", "remit_keyword",
    "dbt_out_count_1h", "dbt_out_count_24h", "dbt_new_payee", "dbt_new_payees_24h",
    "dbt_distinct_payees_24h", "cdt_in_count_1h", "cdt_in_count_24h", "cdt_distinct_senders_24h",
    "cdt_out_count_1h", "pair_count_90d",
}  # fmt: skip
DAY_MS = 86_400_000


def assert_parity(got: pl.DataFrame, want: pl.DataFrame) -> None:
    assert got.columns == ["uetr", *NAMES]
    assert got["uetr"].to_list() == want["uetr"].to_list()
    for name in NAMES:
        g, w = got[name].to_numpy(), want[name].to_numpy()
        if name in INTEGER_FEATURES:
            bad = np.flatnonzero(g != w)
        else:
            bad = np.flatnonzero(~np.isclose(g, w, rtol=1e-9, atol=1e-12))
        if bad.size:
            i = int(bad[0])
            pytest.fail(f"{name}: {bad.size} rows differ; row {i}: offline {g[i]!r}, ref {w[i]!r}")


@pytest.fixture(scope="session")
def dev_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("runs") / "dev"
    build(load_config(CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml"), out)
    return out


@pytest.fixture(scope="session")
def dev_inputs(dev_run: Path) -> pl.DataFrame:
    return read_inputs(dev_run, until_ms=2**62)


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(streams())
def test_offline_matches_reference_on_random_streams(stream: list[dict[str, Any]]) -> None:
    ordered = pl.DataFrame(sorted(stream, key=lambda p: (p["event_ms"], p["uetr"])))
    assert_parity(offline_features(ordered), reference_features(ordered))


def test_offline_matches_reference_on_dev_slice(dev_inputs: pl.DataFrame) -> None:
    start_ms = int(dev_inputs["event_ms"][0]) // DAY_MS * DAY_MS  # runs start at midnight UTC
    first = int(dev_inputs["event_ms"].search_sorted(start_ms + 14 * DAY_MS))  # sim-day 15
    prefix = dev_inputs.head(first + 50_000)  # the 50,000 payments from day 15, with warm-up
    assert prefix.height == first + 50_000
    assert_parity(offline_features(prefix), reference_features(prefix))


def test_offline_matches_reference_on_account_subset(dev_inputs: pl.DataFrame) -> None:
    rng = np.random.default_rng(3)
    accounts = dev_inputs["debtor_account"].unique().sort().to_numpy()
    chosen = rng.choice(accounts, size=300, replace=False).tolist()
    subset = dev_inputs.filter(
        pl.col("debtor_account").is_in(chosen) | pl.col("creditor_account").is_in(chosen)
    )
    assert subset.height > 10_000
    assert_parity(offline_features(subset), reference_features(subset))


def test_offline_handles_self_payments_and_a_null_remittance_column() -> None:
    rows = [payment(1, 0, 0, 0), payment(2, 5, 0, 1), payment(3, 9, 1, 0), payment(4, 9, 0, 0)]
    frame = pl.DataFrame(rows)
    assert frame.schema["remittance_text"] == pl.Null
    assert_parity(offline_features(frame), reference_features(frame))


def test_offline_rejects_unsorted_input() -> None:
    late, early = payment(1, 1_000, 0, 1), payment(2, 0, 1, 0)
    with pytest.raises(ValueError, match="order"):
        offline_features(pl.DataFrame([late, early]))
    with pytest.raises(ValueError, match="order"):
        offline_features(pl.DataFrame([late, late]))


def test_run_features_reads_no_gt_columns(dev_run: Path, tmp_path: Path) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()
    payments = pl.read_parquet(dev_run / "payments.parquet")
    assert any(c.startswith("gt_") for c in payments.columns)
    payments.select(pl.exclude("^gt_.*$")).write_parquet(bare / "payments.parquet")
    until = int(read_inputs(dev_run, until_ms=2**62)["event_ms"][40_000])
    want = run_features(dev_run, until)
    assert want.columns == ["uetr", "event_ms", "amount_cents", *NAMES]
    assert want.height == 40_001
    assert run_features(bare, until).equals(want)


def test_run_features_equals_offline_features_on_the_inputs(dev_run: Path) -> None:
    until = int(read_inputs(dev_run, until_ms=2**62)["event_ms"][20_000])
    inputs = read_inputs(dev_run, until)
    got = run_features(dev_run, until)
    assert got.select("uetr", *NAMES).equals(offline_features(inputs))
    assert got["event_ms"].equals(inputs["event_ms"])
