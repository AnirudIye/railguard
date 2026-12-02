"""The training dataset (spec 8.4, M3 plan D2): matured payments with offline features, the
labels known at T, and time splits.

Features are computed on every payment created up to T - maturity_days, from day 1, so windows
are warm. Rows are the matured payments on days 15 to L (L = as_of_day - maturity_days); days
1 to 14 only warm up the features. A payment is fraud if its label arrived by T.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

from rg_common.features import load_feature_spec
from rg_features.offline import run_features
from rg_train.checks import duplicate_uetrs, ground_truth_columns, maturity_leaks, split_problems
from rg_train.labels import DAY_MS, MATURITY_DAYS, known_by, run_start_ms

WARMUP_DAYS = 14
HASH_CHUNK = 1_000_000  # rows hashed at a time, so the float64 matrix is never copied whole


@dataclass(frozen=True)
class Splits:
    warmup_days: int
    train: tuple[int, int]
    valid: tuple[int, int]
    test: tuple[int, int]

    @classmethod
    def for_as_of(cls, as_of_day: int, maturity_days: int = MATURITY_DAYS) -> "Splits":
        """Test: the last 7 matured days. Validation: the 7 before. Train: the rest."""
        last = as_of_day - maturity_days
        if last - 14 < WARMUP_DAYS + 1:
            raise ValueError(
                f"as-of day {as_of_day} leaves no training day after warm-up "
                f"(needs at least {WARMUP_DAYS + 15 + maturity_days})"
            )
        return cls(
            WARMUP_DAYS, (WARMUP_DAYS + 1, last - 14), (last - 13, last - 7), (last - 6, last)
        )


@dataclass(frozen=True)
class Dataset:
    frame: pl.DataFrame
    run_id: str
    as_of_day: int
    maturity_days: int
    splits: Splits
    sha256: str

    def matrix(self, split: str) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.int64]]:
        """The split's features as float32 (the one cast at the model boundary) and its labels."""
        rows = self.frame.filter(pl.col("split") == split)
        x = rows.select(load_feature_spec().names).to_numpy().astype(np.float32)
        return x, rows["is_fraud"].to_numpy().astype(np.int64)


def dataset_sha256(frame: pl.DataFrame) -> str:
    """G6: sha256 of the UETRs (36 ASCII bytes each), then the float64 feature matrix in C order,
    little-endian, then the labels as uint8, all in row order. Independent of Parquet bytes."""
    uetrs = frame["uetr"]
    if frame.height and (uetrs.str.len_bytes() != 36).any():
        raise ValueError("every UETR must be 36 ASCII characters")
    digest = hashlib.sha256("".join(uetrs.to_list()).encode("ascii"))
    names = load_feature_spec().names
    for start in range(0, frame.height, HASH_CHUNK):
        chunk = frame.slice(start, HASH_CHUNK).select(names).to_numpy()
        digest.update(np.ascontiguousarray(chunk, dtype="<f8"))
    digest.update(frame["is_fraud"].to_numpy().astype(np.uint8))
    return digest.hexdigest()


def build_dataset(run_dir: Path, as_of_day: int, maturity_days: int = MATURITY_DAYS) -> Dataset:
    """The dataset as of sim-day as_of_day; raises ValueError naming any failed data check."""
    splits = Splits.for_as_of(as_of_day, maturity_days)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    if manifest.get("days") is not None and splits.test[1] > manifest["days"]:
        raise ValueError(
            f"run {manifest['run_id']} has {manifest['days']} days, but as-of day {as_of_day} "
            f"needs payments up to day {splits.test[1]}; use an as-of day of at most "
            f"{manifest['days'] + maturity_days}"
        )
    start = run_start_ms(run_dir)
    as_of_ms = start + as_of_day * DAY_MS
    labels = pl.read_parquet(run_dir / "labels.parquet", columns=["uetr", "labelled_at"])
    known = known_by(labels, as_of_ms)
    split = pl.col("day")
    frame = (
        run_features(run_dir, as_of_ms - maturity_days * DAY_MS)
        .with_columns(day=((pl.col("event_ms") - start) // DAY_MS + 1).cast(pl.Int64))
        .filter(pl.col("day").is_between(splits.train[0], splits.test[1]))
        .with_columns(
            is_fraud=pl.col("uetr").is_in(known.implode()),
            split=pl.when(split <= splits.train[1])
            .then(pl.lit("train"))
            .when(split <= splits.valid[1])
            .then(pl.lit("valid"))
            .otherwise(pl.lit("test")),
        )
        .select(
            "uetr",
            "event_ms",
            "day",
            "amount_cents",
            *load_feature_spec().names,
            "is_fraud",
            "split",
        )  # fmt: skip
    )
    problems = (
        maturity_leaks(frame, as_of_ms, maturity_days)
        + split_problems(frame, splits)
        + duplicate_uetrs(frame)
        + ground_truth_columns(frame)
    )
    if problems:
        raise ValueError("data checks failed: " + "; ".join(problems))
    return Dataset(
        frame, str(manifest["run_id"]), as_of_day, maturity_days, splits, dataset_sha256(frame)
    )
