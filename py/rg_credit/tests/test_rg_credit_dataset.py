"""The credit1 features and the out-of-time dataset, on generated loans."""

import json
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
from typer.testing import CliRunner

from rg_common.features import load_feature_spec
from rg_credit.cli import app
from rg_credit.dataset import (
    START,
    TEST_YEARS,
    TRAIN_YEARS,
    VALID_YEARS,
    build_credit_dataset,
    build_loans,
    day_of,
)
from rg_credit.freddie import PERFORMANCE_COLUMNS
from rg_train.dataset import dataset_sha256

WriteYear = Callable[[Path, int, list[dict[str, Any]]], Path]
YEARS = range(1999, 2027)


def small(write_year: WriteYear, folder: Path, **extra: dict[str, Any]) -> Path:
    """Every year with two good loans and one default; `extra` changes one 2010 loan."""
    for year in YEARS:
        loans: list[dict[str, Any]] = [{}, {"rate": "7.0"}, {"statuses": ["03"] * 12, "rate": "8"}]
        if year == 2010:
            loans[0] = extra.get("loan", {})
        write_year(folder / "raw", year, loans)
    return build_loans(folder / "raw", folder / "freddie-r48")


def test_splits_follow_origination_year(credit_run: Path) -> None:
    frame = build_credit_dataset(credit_run).frame.with_columns(
        year=(pl.lit(START) + pl.duration(days=pl.col("day") - 1)).dt.year()
    )
    years = {k[0]: set(g["year"]) for k, g in frame.group_by("split")}
    assert (TRAIN_YEARS, VALID_YEARS, TEST_YEARS) == ((1999, 2018), (2021, 2022), (2023, 2024))
    assert years["train"] == set(range(1999, 2019))
    assert years["valid"] == {2021, 2022}
    assert years["test"] == {2023, 2024}


def test_dataset_shape(credit_run: Path) -> None:
    data = build_credit_dataset(credit_run)
    assert (data.run_id, data.feature_spec, data.maturity_days) == ("freddie-r48", "credit1", 549)
    assert data.as_of_day == day_of(date(2026, 6, 30))
    assert data.frame["uetr"].str.len_bytes().unique().to_list() == [36]
    x, y = data.matrix("train")
    assert x.shape == (y.size, len(load_feature_spec("credit1").names))
    assert 0 < y.mean() < 0.5
    assert build_credit_dataset(credit_run).sha256 == data.sha256
    nudged = data.frame.with_columns(log_upb=np.nextafter(data.frame["log_upb"].to_numpy(), 99.0))
    assert dataset_sha256(nudged, data.spec.names) == data.sha256  # the platform's last bit


def test_unknown_outcomes_are_excluded_and_counted(write_year: WriteYear, tmp_path: Path) -> None:
    run = small(write_year, tmp_path, loan={"statuses": ["00"] * 3, "zero": "96"})
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["years"]["2010"] == {"loans": 3, "defaults": 1, "unknown": 1}
    frame = build_credit_dataset(run).frame
    assert frame.filter(pl.col("day").is_between(day_of(date(2010, 1, 1)), 4300)).height == 2


def test_no_performance_column_in_the_frame(credit_run: Path) -> None:
    columns = set(build_credit_dataset(credit_run).frame.columns)
    assert not columns & set(PERFORMANCE_COLUMNS)


def test_changing_performance_after_the_window_changes_nothing(
    write_year: WriteYear, tmp_path: Path
) -> None:
    a = small(write_year, tmp_path / "a", loan={"statuses": ["00"] * 14})
    b = small(write_year, tmp_path / "b", loan={"statuses": ["00"] * 12 + ["03"] * 9})
    assert build_credit_dataset(a).sha256 == build_credit_dataset(b).sha256


def test_missing_values_are_minus_one(write_year: WriteYear, tmp_path: Path) -> None:
    codes = {
        "credit_score": "9999", "ltv": "999", "cltv": "999", "dti": "999", "mi_pct": "999",
        "units": "99", "borrowers": "99", "occupancy": "9", "first_time_buyer": "9",
        "channel": "9", "property_type": "99", "purpose": "9", "loan_id": "F10Q10000000",
    }  # fmt: skip
    frame = build_credit_dataset(small(write_year, tmp_path, loan=codes)).frame
    row = frame.filter(pl.col("uetr") == "F10Q10000000".rjust(36, "0")).row(0, named=True)
    spec = load_feature_spec("credit1")
    can_be_missing = [f.name for f in spec.features if f.missing_value is not None]
    assert {f.missing_value for f in spec.features} == {-1.0, None}
    assert set(spec.names) - set(can_be_missing) == {"log_upb", "rate_spread", "term_months"}
    assert {name: row[name] for name in can_be_missing} == dict.fromkeys(can_be_missing, -1.0)


def test_rate_spread_is_zero_at_the_median(write_year: WriteYear, tmp_path: Path) -> None:
    # 6.5, 7.0 and 8.0 in one quarter and term band; the unknown loan still counts.
    run = small(write_year, tmp_path, loan={"statuses": ["00"], "zero": "96"})
    frame = build_credit_dataset(run).frame
    year = frame.filter(pl.col("day") == day_of(date(2010, 1, 1))).sort("uetr")
    assert year["rate_spread"].to_list() == [0.0, 1.0]


def test_borrowers_are_capped_at_two(write_year: WriteYear, tmp_path: Path) -> None:
    frame = build_credit_dataset(small(write_year, tmp_path, loan={"borrowers": "4"})).frame
    assert frame["borrowers"].max() == 2.0


def test_edited_loans_file_raises(credit_run: Path, tmp_path: Path) -> None:
    run = shutil.copytree(credit_run, tmp_path / "freddie-r48")
    pl.read_parquet(run / "loans.parquet").head(10).write_parquet(run / "loans.parquet")
    with pytest.raises(ValueError, match="loans.parquet"):
        build_credit_dataset(run)


def test_a_missing_year_raises(write_year: WriteYear, tmp_path: Path) -> None:
    write_year(tmp_path / "raw", 1999, [{}])
    with pytest.raises(ValueError, match="sample_2000.zip"):
        build_loans(tmp_path / "raw", tmp_path / "out")


def test_a_loan_in_two_files_raises(write_year: WriteYear, tmp_path: Path) -> None:
    small(write_year, tmp_path)
    write_year(tmp_path / "raw", 2008, [{"loan_id": "F09Q10000000"}])
    with pytest.raises(ValueError, match="1 loan IDs") as error:
        build_loans(tmp_path / "raw", tmp_path / "out")
    assert "F09Q1" not in str(error.value)


def test_build_prints_counts_and_hides_small_ones(write_year: WriteYear, tmp_path: Path) -> None:
    small(write_year, tmp_path)
    out = tmp_path / "again" / "freddie-r48"
    args = ["build", "--raw", str(tmp_path / "raw"), "--out", str(out)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert (out / "loans.parquet").exists()
    assert "2010" in result.output and "<10" in result.output
    assert "Freddie Mac" in result.output and "F10Q1" not in result.output
