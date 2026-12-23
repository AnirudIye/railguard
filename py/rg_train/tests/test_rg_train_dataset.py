"""The training dataset: maturity, warm-up, time splits, data checks and the canonical hash
(spec 8.4, 10.6 DATA-002 to DATA-005; M3 plan D2)."""

import json
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from rg_common.features import load_feature_spec
from rg_features.offline import run_features
from rg_train.checks import duplicate_uetrs, ground_truth_columns, maturity_leaks, split_problems
from rg_train.cli import app
from rg_train.dataset import Splits, build_dataset, dataset_sha256

NAMES = load_feature_spec().names
S = 1_799_020_800_000  # 2027-01-04T00:00:00Z, the run start
H, DAY = 3_600_000, 86_400_000
T85 = S + 85 * DAY  # T for as-of day 85
CUTOFF = T85 - 30 * DAY  # the last matured instant: day 56 starts here


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def uetr(i: int) -> str:
    return f"00000000-0000-4000-8000-{i:012d}"


def write_run(run_dir: Path, payments: list[int], labels: list[tuple[int, int]]) -> None:
    """Payment i (from 1) is created at payments[i-1] ms; labels are (payment, labelled_at)."""
    run_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(
        [
            {
                "uetr": uetr(i),
                "created_at": iso(ms),
                "amount_cents": 10_000 * i,
                "debtor_account": "CA-901-000000000001",
                "debtor_agent": "901",
                "creditor_account": f"CA-902-00000000000{i}",
                "creditor_agent": "902",
                "remittance_text": None,
                "gt_is_fraud": False,
            }
            for i, ms in enumerate(payments, start=1)
        ]
    ).write_parquet(run_dir / "payments.parquet")
    pl.DataFrame(
        [(uetr(i), True, "ATO", iso(ms), "CUSTOMER_REPORT") for i, ms in labels],
        schema={
            "uetr": pl.String,
            "is_fraud": pl.Boolean,
            "fraud_type": pl.String,
            "labelled_at": pl.String,
            "source": pl.String,
        },  # fmt: skip
        orient="row",
    ).write_parquet(run_dir / "labels.parquet")
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": "hand", "start": "2027-01-04T00:00:00+00:00", "days": 90})
    )


def test_splits_for_as_of_85_match_spec() -> None:
    splits = Splits.for_as_of(85)
    assert splits == Splits(warmup_days=14, train=(15, 41), valid=(42, 48), test=(49, 55))


def test_splits_need_at_least_one_training_day() -> None:
    assert Splits.for_as_of(59).train == (15, 15)
    with pytest.raises(ValueError, match="as-of day"):
        Splits.for_as_of(58)


def test_maturity_edges(tmp_path: Path) -> None:
    write_run(
        tmp_path,
        [
            S + 13 * DAY + H,  # 1: day 14, warm-up only
            S + 14 * DAY,  # 2: first instant of day 15, train; labelled 1 ms after T: legitimate
            S + 55 * DAY - 1,  # 3: last instant of day 55, test; labelled exactly at T: fraud
            CUTOFF,  # 4: matured exactly, but on day 56, outside the splits
            CUTOFF + 1,  # 5: not matured
        ],
        labels=[(2, T85 + 1), (3, T85)],
    )
    data = build_dataset(tmp_path, as_of_day=85)
    assert data.frame["uetr"].to_list() == [uetr(2), uetr(3)]
    assert data.frame["is_fraud"].to_list() == [False, True]
    assert data.frame["split"].to_list() == ["train", "test"]
    assert data.frame["day"].to_list() == [15, 55]
    assert (data.run_id, data.as_of_day, data.maturity_days) == ("hand", 85, 30)


def test_features_are_prefix_invariant(dev_run: Path) -> None:
    day20 = S + 20 * DAY - 1
    prefix = run_features(dev_run, day20)
    whole = run_features(dev_run, S + 30 * DAY)
    assert whole.height > prefix.height > 300_000
    assert whole.head(prefix.height).equals(prefix)


def frame(days: list[int], splits: list[str], ms: list[int] | None = None) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "uetr": [uetr(i) for i in range(len(days))],
            "event_ms": ms or [S + (d - 1) * DAY for d in days],
            "day": days,
            "split": splits,
            "is_fraud": [False] * len(days),
        }
    )


def test_each_check_catches_its_problem() -> None:
    splits = Splits.for_as_of(85)
    good = frame([15, 42, 55], ["train", "valid", "test"])
    assert maturity_leaks(good, T85, 30) == []
    assert split_problems(good, splits) == []
    assert duplicate_uetrs(good) == []
    assert ground_truth_columns(good) == []

    late = frame([55], ["test"], ms=[CUTOFF + 1])
    assert maturity_leaks(late, T85, 30)[0].startswith("DATA-002")
    overlap = Splits(14, (15, 42), (42, 48), (49, 55))
    assert split_problems(good, overlap)[0].startswith("DATA-003")
    backwards = Splits(14, (42, 48), (15, 41), (49, 55))
    assert split_problems(good, backwards)[0].startswith("DATA-003")
    misplaced = frame([15, 42, 55], ["train", "test", "test"])
    assert split_problems(misplaced, splits)[0].startswith("DATA-003")
    warmup = frame([14], ["train"])
    assert split_problems(warmup, splits)[0].startswith("DATA-003")
    repeated = pl.concat([good, good.head(1)])
    assert duplicate_uetrs(repeated)[0].startswith("DATA-004")
    leaked = good.with_columns(gt_is_fraud=pl.lit(True))
    assert ground_truth_columns(leaked)[0].startswith("DATA-005")


def test_dev_dataset_splits_and_columns(dev_run: Path) -> None:
    data = build_dataset(dev_run, as_of_day=60)
    assert data.splits == Splits(14, (15, 16), (17, 23), (24, 30))
    assert data.frame.columns == [
        "uetr", "event_ms", "day", "amount_cents", *NAMES, "is_fraud", "split", "recent", "weight"
    ]  # fmt: skip
    assert data.frame["day"].min() == 15 and data.frame["day"].max() == 30
    for split in ("train", "valid", "test"):
        x, y = data.matrix(split)
        rows = data.frame.filter(pl.col("split") == split)
        assert x.dtype == np.float32 and x.shape == (rows.height, 25)
        assert y.tolist() == rows["is_fraud"].cast(pl.Int64).to_list()
        assert y.sum() > 0
    assert data.sha256 == dataset_sha256(data.frame)


def test_dataset_hash_is_canonical(dev_run: Path, tmp_path: Path) -> None:
    data = build_dataset(dev_run, as_of_day=60)
    f = data.frame.head(5_000)
    base = dataset_sha256(f)
    f.write_parquet(tmp_path / "d.parquet")
    assert dataset_sha256(pl.read_parquet(tmp_path / "d.parquet")) == base
    flipped = f.with_columns(is_fraud=pl.int_range(pl.len()).eq(7) ^ pl.col("is_fraud"))
    assert dataset_sha256(flipped) != base
    nudged = f["dbt_age_days"].to_numpy().copy()
    nudged[11] = np.nextafter(nudged[11], np.inf)
    assert dataset_sha256(f.with_columns(dbt_age_days=nudged)) != base
    swapped = pl.concat([f.slice(1, 1), f.slice(0, 1), f.slice(2)])
    assert dataset_sha256(swapped) != base


@pytest.mark.parametrize("name", ["amount_log", "dbt_out_sum_log_24h", "dbt_in_sum_log_1h"])
def test_dataset_hash_leaves_out_a_logs_last_bit(dev_run: Path, name: str) -> None:
    """It depends on the platform (Open 24), so a dataset rebuilt on another one would differ."""
    f = build_dataset(dev_run, as_of_day=60).frame.head(50_000)
    base, raw = dataset_sha256(f), dataset_sha256(f, raw_logs=True)
    value = f[name].to_numpy()
    for direction in (-np.inf, np.inf):
        # log1p(0) is exactly 0 everywhere
        off = np.where(value > 0, np.nextafter(value, direction), value)
        nudged = f.with_columns(pl.Series(name, off))
        assert dataset_sha256(nudged) == base
        assert dataset_sha256(nudged, raw_logs=True) != raw  # as before 22 Dec 2026
    cent = value.copy()
    cent[value.argmax()] = np.log1p(np.expm1(value.max()) + 0.01)
    assert dataset_sha256(f.with_columns(pl.Series(name, cent))) != base


def test_build_dataset_ignores_gt_columns(dev_run: Path, tmp_path: Path) -> None:
    bare = tmp_path / "bare"
    shutil.copytree(dev_run, bare)
    payments = pl.read_parquet(bare / "payments.parquet")
    payments.select(pl.exclude("^gt_.*$")).write_parquet(bare / "payments.parquet")
    with_gt, without = build_dataset(dev_run, 60), build_dataset(bare, 60)
    assert without.frame.equals(with_gt.frame)
    assert without.sha256 == with_gt.sha256


def test_build_dataset_command_writes_the_dataset_and_prints_its_hash(tmp_path: Path) -> None:
    write_run(tmp_path / "run", [S + 14 * DAY, S + 50 * DAY], labels=[(2, S + 60 * DAY)])
    out = tmp_path / "d.parquet"
    args = ["build-dataset", "--run", str(tmp_path / "run"), "--as-of-day", "85", "--out", str(out)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    printed = json.loads(result.output)
    assert printed["rows"] == 2
    assert printed["by_split"]["test"] == {"rows": 1, "fraud": 1}
    assert printed["dataset_sha256"] == dataset_sha256(pl.read_parquet(out))


def test_build_dataset_refuses_an_as_of_day_past_the_run(tmp_path: Path) -> None:
    write_run(tmp_path, [S + 14 * DAY, S + 30 * DAY], labels=[(2, S + 40 * DAY)])
    manifest = json.loads((tmp_path / "manifest.json").read_text()) | {"days": 40}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="40 days"):
        build_dataset(tmp_path, as_of_day=85)  # needs days up to 55


EDGES = [S + 14 * DAY - 1, S + 14 * DAY, S + 30 * DAY, S + 55 * DAY - 1, CUTOFF, CUTOFF + 1]
LABEL_TIMES = [None, T85 - 1, T85, T85 + 1, CUTOFF]


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(
        st.tuples(st.sampled_from(EDGES), st.sampled_from(LABEL_TIMES)), min_size=1, max_size=8
    )
)
def test_maturity_rules_hold_for_any_payments_and_labels(
    rows: list[tuple[int, int | None]],
) -> None:
    """A row is in the dataset iff it was created by T - 30 days on days 15 to 55; it is fraud
    iff its label arrived by T."""
    with tempfile.TemporaryDirectory() as tmp:
        labels = [(i, at) for i, (_, at) in enumerate(rows, start=1) if at is not None]
        write_run(Path(tmp), [ms for ms, _ in rows], labels)
        frame = build_dataset(Path(tmp), as_of_day=85).frame
    want = {
        uetr(i): at is not None and at <= T85
        for i, (ms, at) in enumerate(rows, start=1)
        if ms <= CUTOFF and 15 <= (ms - S) // DAY + 1 <= 55
    }
    assert dict(zip(frame["uetr"], frame["is_fraud"], strict=True)) == want


def recent_run(run_dir: Path) -> None:
    """Payments, in order: 1 train day 15, 2 train day 21, 3 train day 31, 4 valid, 5 test,
    6 immature and labelled by T (recent positive), 7 immature unlabelled, 8 immature labelled
    after T."""
    write_run(
        run_dir,
        [S + 14 * DAY, S + 20 * DAY, S + 30 * DAY, S + 45 * DAY, S + 52 * DAY,
         S + 60 * DAY, S + 70 * DAY, S + 75 * DAY],
        labels=[(1, T85 - 1), (5, T85 - 1), (6, T85 - 1), (8, T85 + 1)],
    )  # fmt: skip


def test_recent_positives_join_train_only(tmp_path: Path) -> None:
    recent_run(tmp_path)
    base = build_dataset(tmp_path, 85)
    data = build_dataset(tmp_path, 85, recent_positives=True)
    new = data.frame.filter(pl.col("recent"))
    assert new["uetr"].to_list() == [uetr(6)]
    assert new["split"].to_list() == ["train"] and new["is_fraud"].to_list() == [True]
    held_out = pl.col("split") != "train"
    assert data.frame.filter(held_out).equals(base.frame.filter(held_out))
    assert (
        data.frame.filter(~pl.col("recent"))
        .drop("recent", "weight")
        .equals(base.frame.drop("recent", "weight"))
    )
    assert (
        uetr(7) not in data.frame["uetr"].to_list() and uetr(8) not in data.frame["uetr"].to_list()
    )
    assert data.sha256 != base.sha256


def test_recency_weight_doubles_newest_14_train_days(tmp_path: Path) -> None:
    recent_run(tmp_path)
    data = build_dataset(tmp_path, 85, recent_positives=True, recency_weight_days=14)
    weights = dict(zip(data.frame["uetr"], data.frame["weight"], strict=True))
    # train is days 15 to 41, so the newest 14 are days 28 to 41
    assert weights == {uetr(1): 1.0, uetr(2): 1.0, uetr(3): 2.0, uetr(4): 1.0, uetr(5): 1.0,
                       uetr(6): 2.0}  # fmt: skip
    assert data.frame["weight"].dtype == pl.Float64


def test_recent_negatives_join_train_only_at_weight_1(tmp_path: Path) -> None:
    recent_run(tmp_path)
    a3 = build_dataset(tmp_path, 85, recent_positives=True, recency_weight_days=14)
    data = build_dataset(
        tmp_path, 85, recent_positives=True, recent_negatives=True, recency_weight_days=14
    )
    new = data.frame.filter(pl.col("recent") & ~pl.col("is_fraud"))
    # 7 is unlabelled, 8 is labelled only after T: both are negatives as of T
    assert new["uetr"].to_list() == [uetr(7), uetr(8)]
    assert new["split"].to_list() == ["train", "train"] and new["weight"].to_list() == [1.0, 1.0]
    old = data.frame.filter(~pl.col("uetr").is_in([uetr(7), uetr(8)]))
    assert old.equals(a3.frame)  # A3 positive, matured rows, weights, valid and test unchanged
    assert data.sha256 != a3.sha256
    with pytest.raises(ValueError, match="recent_positives"):
        build_dataset(tmp_path, 85, recent_negatives=True)


def test_default_build_hash_unchanged(dev_run: Path, tmp_path: Path) -> None:
    data = build_dataset(dev_run, as_of_day=60)
    # All weights 1.0, so the hash is G6's v1 hash (UETRs, features, labels) with no weight term.
    assert data.frame.height == 308_209
    assert data.sha256 == dataset_sha256(data.frame.drop("weight"))
    assert (data.frame["weight"] == 1.0).all() and not data.frame["recent"].any()


def test_v2_dataset_caps_ages(dev_run: Path) -> None:
    """features.v2 (ADR-014): the v1 rows and labels, with both ages capped at 14."""
    v1 = build_dataset(dev_run, as_of_day=60)
    v2 = build_dataset(dev_run, as_of_day=60, feature_spec="v2")
    assert v2.feature_spec == "v2" and v1.feature_spec == "v1"
    assert (v1.frame["dbt_age_days"] > 14).any()  # the dev world is old enough to tell
    for name in ("dbt_age_days", "cdt_age_days"):
        assert v2.frame[name].to_list() == [min(a, 14.0) for a in v1.frame[name].to_list()]
    assert v2.frame.drop("dbt_age_days", "cdt_age_days").equals(
        v1.frame.drop("dbt_age_days", "cdt_age_days")
    )
    assert v2.sha256 != v1.sha256


def test_dataset_hash_defaults_to_v1_names(dev_run: Path) -> None:
    data = build_dataset(dev_run, as_of_day=60)
    assert dataset_sha256(data.frame) == dataset_sha256(data.frame, NAMES) == data.sha256
    assert data.spec.names == NAMES
    assert dataset_sha256(data.frame, NAMES[:3]) != data.sha256
