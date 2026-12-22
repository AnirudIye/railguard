"""The training dataset (spec 8.4, M3 plan D2): matured payments with offline features, the
labels known at T, and time splits.

Features are computed on every payment created up to T - maturity_days, from day 1, so windows
are warm. Rows are the matured payments on days 15 to L (L = as_of_day - maturity_days); days
1 to 14 only warm up the features. A payment is fraud if its label arrived by T.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

from rg_common.features import FeatureSpec, load_feature_spec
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
    feature_spec: str = "v1"

    @property
    def spec(self) -> FeatureSpec:
        return load_feature_spec(self.feature_spec)

    def matrix(self, split: str) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.int64]]:
        """The split's features as float32 (the one cast at the model boundary) and its labels."""
        rows = self.frame.filter(pl.col("split") == split)
        x = rows.select(self.spec.names).to_numpy().astype(np.float32)
        return x, rows["is_fraud"].to_numpy().astype(np.int64)


def dataset_sha256(
    frame: pl.DataFrame, names: Sequence[str] | None = None, *, raw_logs: bool = False
) -> str:
    """G6: sha256 of the UETRs (36 ASCII bytes each), then the float64 feature matrix in C order,
    little-endian, then the labels as uint8, all in row order. Independent of Parquet bytes and of
    the platform: a log's last bit isn't, so each log goes in as the whole cents behind it (for
    log_upb, less 100). raw_logs hashes the logs themselves, as versions trained before 22 Dec 2026
    recorded. names is the matrix's features; None means v1's."""
    uetrs = frame["uetr"]
    if frame.height and (uetrs.str.len_bytes() != 36).any():
        raise ValueError("every UETR must be 36 ASCII characters")
    digest = hashlib.sha256("".join(uetrs.to_list()).encode("ascii"))
    names = load_feature_spec().names if names is None else names
    logs = [i for i, name in enumerate(names) if "log" in name.split("_") and not raw_logs]
    for start in range(0, frame.height, HASH_CHUNK):
        chunk = frame.slice(start, HASH_CHUNK).select(names).to_numpy()
        matrix = np.array(chunk, dtype="<f8", order="C")  # a copy, to write to
        matrix[:, logs] = np.rint(np.expm1(matrix[:, logs]) * 100)
        digest.update(matrix)
    digest.update(frame["is_fraud"].to_numpy().astype(np.uint8))
    if "weight" in frame.columns and (frame["weight"] != 1.0).any():  # v1 hashes stay as they were
        digest.update(np.ascontiguousarray(frame["weight"].to_numpy(), dtype="<f8"))
    return digest.hexdigest()


def build_dataset(
    run_dir: Path,
    as_of_day: int,
    maturity_days: int = MATURITY_DAYS,
    *,
    feature_spec: str = "v1",
    recent_positives: bool = False,
    recent_negatives: bool = False,
    recency_weight_days: int = 0,
) -> Dataset:
    """The dataset as of sim-day as_of_day; raises ValueError naming any failed data check.

    The training rule (M8 A3, A8): with recent_positives, immature payments with a label known by
    T join train as `recent` fraud rows; with recent_negatives too, so do the other immature
    payments (no label known by T) as `recent` non-fraud rows. Valid and test stay matured-only.
    weight is 1 for recent negatives; 2 for recent positives and for matured train rows in the
    newest recency_weight_days train days; else 1. feature_spec names the features.<v>.yaml whose
    caps apply to the v1 features (ADR-014); v1, the default, is what metas without one mean."""
    if recent_negatives and not recent_positives:
        raise ValueError("recent_negatives needs recent_positives")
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
    split, cutoff = pl.col("day"), as_of_ms - maturity_days * DAY_MS
    caps = load_feature_spec(feature_spec).caps
    frame = (
        run_features(run_dir, as_of_ms if recent_positives else cutoff)
        .with_columns(pl.col(n).clip(upper_bound=c) for n, c in caps.items())
        .with_columns(
            day=((pl.col("event_ms") - start) // DAY_MS + 1).cast(pl.Int64),
            is_fraud=pl.col("uetr").is_in(known.implode()),
            recent=pl.col("event_ms") > cutoff,
        )
        .filter(
            pl.col("recent") & (pl.col("is_fraud") | recent_negatives)
            | ~pl.col("recent") & pl.col("day").is_between(splits.train[0], splits.test[1])
        )
        .with_columns(
            split=pl.when(pl.col("recent") | (split <= splits.train[1]))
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
            "recent",
            weight=pl.when(
                pl.col("recent") & pl.col("is_fraud")
                | ~pl.col("recent")
                & (pl.col("split") == "train")
                & (split > splits.train[1] - recency_weight_days)
            )
            .then(2.0)
            .otherwise(1.0)
            .cast(pl.Float64),
        )  # fmt: skip
    )
    problems = (
        maturity_leaks(frame, as_of_ms, maturity_days)
        + split_problems(frame.filter(~pl.col("recent")), splits)
        + duplicate_uetrs(frame)
        + ground_truth_columns(frame)
    )
    if problems:
        raise ValueError("data checks failed: " + "; ".join(problems))
    return Dataset(
        frame,
        str(manifest["run_id"]),
        as_of_day,
        maturity_days,
        splits,
        dataset_sha256(frame),
        feature_spec,
    )
