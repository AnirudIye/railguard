"""The credit dataset (ADR-016): loans with a known 12-month outcome, credit1 features, and splits
by origination year.

It comes back as rg_train's Dataset so the trainer and the workbench can use it unchanged, which
means its columns keep their payments names: `uetr` is the loan ID padded to 36 characters,
`is_fraud` the default flag, `amount_cents` the original balance, and `day` the first day of the
origination quarter, counted from 1 January 1999 as day 1.
"""

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from rg_common.features import load_feature_spec
from rg_credit.freddie import AS_OF, load_year
from rg_train.checks import duplicate_uetrs, maturity_leaks, split_problems
from rg_train.dataset import Dataset, Splits, dataset_sha256
from rg_train.labels import DAY_MS, run_start_ms

RELEASE = "R48"
RUN_ID = "freddie-r48"
FEATURE_SPEC = "credit1"
START = date(1999, 1, 1)
# About six months from the quarter's start to the first payment, then 12 reports. The few loans
# that take longer have an unknown outcome when their 12 months end after AS_OF.
MATURITY_DAYS = 549
TRAIN_YEARS = (1999, 2018)
VALID_YEARS = (2021, 2022)  # calibration, the cutoff and the challenger's settings
TEST_YEARS = (2023, 2024)
SHORT_TERM_MONTHS = 180


def day_of(when: date) -> int:
    return (when - START).days + 1


def date_of(day: int) -> date:
    return START + timedelta(days=day - 1)


def quarter_of(day: int) -> str:
    when = date_of(day)
    return f"{when.year} Q{(when.month + 2) // 3}"


def _days(years: tuple[int, int]) -> tuple[int, int]:
    return day_of(date(years[0], 1, 1)), day_of(date(years[1], 12, 31))


SPLITS = Splits(0, _days(TRAIN_YEARS), _days(VALID_YEARS), _days(TEST_YEARS))


def _file_sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build_loans(raw_dir: Path, out_dir: Path) -> Path:
    """loans.parquet and manifest.json in out_dir, from every sample_YYYY.zip in raw_dir."""
    paths = {int(p.stem[-4:]): p for p in sorted(raw_dir.glob("sample_[0-9][0-9][0-9][0-9].zip"))}
    missing = [
        f"sample_{y}.zip"
        for first, last in (TRAIN_YEARS, VALID_YEARS, TEST_YEARS)
        for y in range(first, last + 1)
        if y not in paths
    ]
    if missing:
        raise ValueError(f"{raw_dir} lacks {', '.join(missing)} (README.md says where to get them)")
    loans = pl.concat(load_year(p) for p in paths.values()).sort("quarter_start", "loan_id")
    repeated = loans.height - loans["loan_id"].n_unique()
    if repeated:
        raise ValueError(f"{raw_dir}: {repeated} loan IDs appear in more than one file")
    out_dir.mkdir(parents=True, exist_ok=True)
    loans.write_parquet(out_dir / "loans.parquet", compression="zstd")
    years = (
        loans.group_by(year=pl.col("quarter_start").dt.year())
        .agg(
            loans=pl.len(),
            defaults=(pl.col("outcome") == "DEFAULT").sum(),
            unknown=(pl.col("outcome") == "UNKNOWN").sum(),
        )
        .sort("year")
    )
    manifest = {
        "run_id": out_dir.name,
        "release": RELEASE,
        "start": f"{START.isoformat()}T00:00:00+00:00",
        "sources": {p.name: _file_sha256(p) for p in paths.values()},
        "loans_sha256": _file_sha256(out_dir / "loans.parquet"),
        "years": {
            str(r["year"]): {k: r[k] for k in ("loans", "defaults", "unknown")}
            for r in years.to_dicts()
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return out_dir


def _is(column: str, code: str) -> pl.Expr:
    """1 or 0, and null where the code is not available."""
    return (pl.col(column) == code).cast(pl.Float64)


def _features(loans: pl.DataFrame) -> pl.DataFrame:
    """credit1, over every loan: the unknown outcomes and left-out years count in the medians."""
    term_band = pl.col("term_months") <= SHORT_TERM_MONTHS
    spec = load_feature_spec(FEATURE_SPEC)
    exprs = {
        "log_upb": pl.col("upb").log(),
        "rate_spread": pl.col("rate") - pl.col("rate").median().over("quarter_start", term_band),
        "borrowers": pl.col("borrowers").clip(upper_bound=2),
        "first_time_buyer": _is("first_time_buyer", "Y"),
        "is_investor": _is("occupancy", "I"),
        "is_second_home": _is("occupancy", "S"),
        "is_purchase": _is("purpose", "P"),
        "is_cash_out": _is("purpose", "C"),
        "is_condo": _is("property_type", "CO"),
        "is_manufactured": _is("property_type", "MH"),
        "is_retail_channel": _is("channel", "R"),
    }
    values = {
        f.name: exprs.get(f.name, pl.col(f.name)).fill_null(f.missing_value)
        if f.missing_value is not None
        else exprs.get(f.name, pl.col(f.name))
        for f in spec.features
    }
    return loans.with_columns(**values)


def build_credit_dataset(run_dir: Path) -> Dataset:
    """The dataset from a build_loans folder; raises ValueError naming any failed data check."""
    manifest: dict[str, Any] = json.loads((run_dir / "manifest.json").read_text())
    if _file_sha256(run_dir / "loans.parquet") != manifest["loans_sha256"]:
        raise ValueError(f"{run_dir / 'loans.parquet'} doesn't match its manifest; build it again")
    names = load_feature_spec(FEATURE_SPEC).names
    start = run_start_ms(run_dir)
    ranges = {"train": SPLITS.train, "valid": SPLITS.valid, "test": SPLITS.test}
    day = pl.col("day")
    frame = (
        _features(pl.read_parquet(run_dir / "loans.parquet"))
        .with_columns(day=(pl.col("quarter_start") - START).dt.total_days() + 1)
        .with_columns(
            split=pl.coalesce(
                pl.when(day.is_between(*span)).then(pl.lit(name)) for name, span in ranges.items()
            )
        )
        .filter(pl.col("split").is_not_null() & (pl.col("outcome") != "UNKNOWN"))
        .select(
            uetr=pl.col("loan_id").str.pad_start(36, "0"),
            event_ms=start + (day - 1) * DAY_MS,
            day=day,
            amount_cents=(pl.col("upb") * 100).cast(pl.Int64),
            **{n: pl.col(n) for n in names},
            is_fraud=pl.col("outcome") == "DEFAULT",
            split=pl.col("split"),
            recent=pl.lit(False),
            weight=pl.lit(1.0),
        )
    )
    as_of_day = day_of(AS_OF)
    blank = frame.select(pl.any_horizontal(pl.col(names).is_null()).sum()).item()
    problems = (
        maturity_leaks(frame, start + as_of_day * DAY_MS, MATURITY_DAYS)
        + split_problems(frame, SPLITS)
        + duplicate_uetrs(frame)
        + ([f"{blank} rows have a blank rate, balance or term"] if blank else [])
    )
    if problems:
        raise ValueError("data checks failed: " + "; ".join(problems))
    return Dataset(
        frame,
        str(manifest["run_id"]),
        as_of_day,
        MATURITY_DAYS,
        SPLITS,
        dataset_sha256(frame, names),
        FEATURE_SPEC,
    )
