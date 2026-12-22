from dataclasses import replace
from pathlib import Path
from typing import cast

import numpy as np
import polars as pl

import rg_train
from rg_common.features import load_feature_spec
from rg_common.inventory import TestStatus
from rg_train.dataset import Dataset, Splits
from rg_train.labels import DAY_MS, run_start_ms
from rg_wb.evidence import Evidence
from rg_wb.suite import TESTS, load_thresholds
from rg_wb.suite.data import (
    a3_rows,
    data_001,
    data_002,
    data_003,
    data_004,
    data_005,
    recent_negative_rows,
)


def as_of_ms(ds: Dataset, small_run: Path) -> int:
    return run_start_ms(small_run) + ds.as_of_day * DAY_MS


def test_leaky_fixture_fails_data_002(dev_dataset: Dataset, small_run: Path) -> None:  # §14 M5
    as_of, maturity = as_of_ms(dev_dataset, small_run), dev_dataset.maturity_days
    leaky = dev_dataset.frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 0)
        .then(as_of)
        .otherwise(pl.col("event_ms"))
        .alias("event_ms")
    )
    assert data_002(dev_dataset.frame, as_of, maturity).status is TestStatus.PASS
    out = data_002(leaky, as_of, maturity)
    assert out.status is TestStatus.FAIL and out.value == 1


def test_data_001_flags_a_rate_outside_the_declared_range(dev_dataset: Dataset) -> None:
    spec = load_feature_spec()
    frame = dev_dataset.frame
    # The 40-day world's cold start puts two sentinel rates over the ranges set from the dev and
    # full worlds, so build a frame whose every sentinel rate sits mid-range.
    fixes = [
        pl.Series(
            f.name,
            np.where(
                np.arange(frame.height) < mid * frame.height, cast(float, f.missing_value), 1.0
            ),
        )
        for f in spec.features
        if f.sentinel_rate and (mid := sum(f.sentinel_rate) / 2) is not None
    ]
    in_range = frame.with_columns(fixes)
    assert data_001(in_range, spec).status is TestStatus.PASS
    name = next(f.name for f in spec.features if f.sentinel_rate)
    swamped = in_range.with_columns(pl.lit(-1.0).alias(name))
    out = data_001(swamped, spec)
    assert out.status is TestStatus.FAIL and list(out.details["out_of_range"]) == [name]
    nulled = in_range.with_columns(pl.lit(None, pl.Float64).alias(spec.names[0]))
    assert list(data_001(nulled, spec).details["out_of_range"]) == [spec.names[0]]


def test_data_003_flags_overlapping_windows(dev_dataset: Dataset) -> None:
    assert data_003(dev_dataset.frame, dev_dataset.splits).status is TestStatus.PASS
    s = dev_dataset.splits
    overlapping = Splits(s.warmup_days, (s.train[0], s.valid[1]), s.valid, s.test)
    assert data_003(dev_dataset.frame, overlapping).status is TestStatus.FAIL


def test_data_004_counts_duplicate_uetrs(dev_dataset: Dataset) -> None:
    assert data_004(dev_dataset.frame).status is TestStatus.PASS
    doubled = pl.concat([dev_dataset.frame, dev_dataset.frame.head(3)])
    out = data_004(doubled)
    assert out.status is TestStatus.FAIL and out.value == 3


def test_data_005_finds_gt_in_training_code_and_columns(tmp_path: Path) -> None:
    gt = "gt" + "_is_fraud"  # spelled in two parts so the isolation scan doesn't see it here
    frame = pl.DataFrame({"uetr": ["a"], "x": [1.0]})
    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "train.py").write_text("x = 1\n")
    assert data_005(frame, clean).status is TestStatus.PASS
    planted = tmp_path / "planted"
    planted.mkdir()
    (planted / "train.py").write_text(f'cols = ["{gt}"]\n')
    out = data_005(frame.with_columns(pl.lit(1).alias(gt)), planted)
    assert out.status is TestStatus.FAIL
    assert out.details["columns"] == [gt] and out.details["code"] == ["train.py:1"]
    assert data_005(frame, planted).details["columns"] == []
    assert data_005(frame.with_columns(pl.lit(1).alias(gt)), clean).status is TestStatus.FAIL


def test_data_005_exempts_two_files_not_every_file_of_their_name(tmp_path: Path) -> None:
    gt = "gt" + "_is_fraud"
    (tmp_path / "sub").mkdir()
    for path in ("honesty.py", "checks.py", "sub/checks.py"):
        (tmp_path / path).write_text(f'x = "{gt}"\n')
    (tmp_path / "ok.py").write_text("wgt_sum = 1\n")  # not the prefix, only inside a word
    assert data_005(pl.DataFrame({"x": [1.0]}), tmp_path).details["code"] == ["sub/checks.py:1"]


def test_data_005_default_scan_passes_on_the_real_training_code(dev_dataset: Dataset) -> None:
    assert data_005(dev_dataset.frame).status is TestStatus.PASS


def test_data_005_says_which_code_it_scanned(small_evidence: Evidence) -> None:
    out = TESTS["DATA-005"].run(small_evidence, load_thresholds())
    assert out.details["scanned"] == str(Path(rg_train.__file__).parent)
    assert out.details["version_git_commit"] == small_evidence.artifacts.meta["git_commit"]
    assert "installed" in out.details["note"]


def test_data_002_value_counts_every_leak(dev_dataset: Dataset, small_run: Path) -> None:
    as_of, n = as_of_ms(dev_dataset, small_run), 3
    leaky = dev_dataset.frame.with_columns(
        pl.when(pl.int_range(pl.len()) < n)
        .then(as_of)
        .otherwise(pl.col("event_ms"))
        .alias("event_ms")
    )
    assert data_002(leaky, as_of, dev_dataset.maturity_days).value == n


def test_data_003_names_each_kind_of_split_problem(dev_dataset: Dataset) -> None:
    frame, s = dev_dataset.frame, dev_dataset.splits
    outside = frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 0)
        .then(s.test[1] + 5)
        .otherwise(pl.col("day"))
        .alias("day")
    )
    out = data_003(outside, s)
    assert out.status is TestStatus.FAIL and any("outside" in p for p in out.details["problems"])
    unsplit = frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 0)
        .then(pl.lit("holdout"))
        .otherwise(pl.col("split"))
        .alias("split")
    )
    assert any("no split" in p for p in data_003(unsplit, s).details["problems"])
    out_of_order = Splits(s.warmup_days, s.test, s.valid, s.train)
    assert data_003(frame, out_of_order).status is TestStatus.FAIL


def test_an_empty_frame_never_passes(dev_dataset: Dataset, small_run: Path) -> None:
    empty = dev_dataset.frame.head(0)
    for out in (
        data_001(empty, load_feature_spec()),
        data_002(empty, as_of_ms(dev_dataset, small_run), dev_dataset.maturity_days),
        data_003(empty, dev_dataset.splits),
        data_004(empty),
    ):
        assert out.status is TestStatus.FAIL and "no rows" in out.details["reason"]
        assert out.threshold


def _recent(
    ds: Dataset, as_of: int, n: int, *, fraud: bool = True, split: str = "train"
) -> pl.DataFrame:
    """The first n rows moved to 1 day before the as-of time (immature), in `split`, with the
    given fraud flag: what the M8 A3 rule adds to train, or a leak that looks like it."""
    first = pl.int_range(pl.len()) < n
    return ds.frame.with_columns(
        event_ms=pl.when(first).then(as_of - DAY_MS).otherwise(pl.col("event_ms")),
        day=pl.when(first).then(ds.as_of_day).otherwise(pl.col("day")),
        split=pl.when(first).then(pl.lit(split)).otherwise(pl.col("split")),
        is_fraud=pl.when(first).then(fraud).otherwise(pl.col("is_fraud")),
    )


def _labels(frame: pl.DataFrame, n: int, at_ms: int) -> pl.DataFrame:
    return frame.head(n).select("uetr", labelled_ms=pl.lit(at_ms, pl.Int64))


def test_a3_rows_pass_data_002_and_003_when_the_rule_declares_them(
    dev_dataset: Dataset, small_run: Path
) -> None:
    as_of, maturity = as_of_ms(dev_dataset, small_run), dev_dataset.maturity_days
    frame = _recent(dev_dataset, as_of, 3)
    allowed = a3_rows(frame, as_of, maturity, _labels(frame, 3, as_of))
    assert allowed.len() == 3
    out = data_002(frame, as_of, maturity, allowed)
    assert out.status is TestStatus.PASS and out.value == 0
    assert out.details["a3_rows_allowed"] == 3 and "3 A3 rows" in str(out.threshold)
    assert "A3" in out.details["reason"]
    out3 = data_003(frame, dev_dataset.splits, allowed)
    assert out3.status is TestStatus.PASS and out3.details["a3_rows_allowed"] == 3
    # without the rule (versions before M8) the same rows fail as before
    assert data_002(frame, as_of, maturity).value == 3
    assert data_003(frame, dev_dataset.splits).status is TestStatus.FAIL


def test_immature_non_fraud_unlabelled_or_non_train_rows_still_fail(
    dev_dataset: Dataset, small_run: Path
) -> None:
    as_of, maturity = as_of_ms(dev_dataset, small_run), dev_dataset.maturity_days
    for frame, labelled in (
        (_recent(dev_dataset, as_of, 2, fraud=False), 2),  # not fraud
        (_recent(dev_dataset, as_of, 2), 0),  # fraud flag but no label in the run
        (_recent(dev_dataset, as_of, 2, split="valid"), 2),  # A3 rows are train only
    ):
        allowed = a3_rows(frame, as_of, maturity, _labels(frame, labelled, as_of))
        out = data_002(frame, as_of, maturity, allowed)
        assert out.status is TestStatus.FAIL and out.value == 2
        assert data_003(frame, dev_dataset.splits, allowed).status is TestStatus.FAIL


def test_a3_row_labelled_after_the_as_of_day_fails(dev_dataset: Dataset, small_run: Path) -> None:
    as_of, maturity = as_of_ms(dev_dataset, small_run), dev_dataset.maturity_days
    frame = _recent(dev_dataset, as_of, 1)
    allowed = a3_rows(frame, as_of, maturity, _labels(frame, 1, as_of + 1))
    assert allowed.len() == 0
    assert data_002(frame, as_of, maturity, allowed).status is TestStatus.FAIL
    assert data_003(frame, dev_dataset.splits, allowed).status is TestStatus.FAIL


def test_recent_negatives_pass_data_002_and_003_with_a3_positives(
    dev_dataset: Dataset, small_run: Path
) -> None:
    as_of, maturity = as_of_ms(dev_dataset, small_run), dev_dataset.maturity_days
    first2 = pl.int_range(pl.len()) < 2
    # rows 0-1 become A3 positives, rows 2-4 immature unlabelled negatives
    frame = _recent(dev_dataset, as_of, 5, fraud=False).with_columns(
        is_fraud=pl.when(first2).then(True).otherwise(pl.col("is_fraud"))
    )
    labels = _labels(frame, 2, as_of)
    a3, neg = (
        a3_rows(frame, as_of, maturity, labels),
        recent_negative_rows(frame, as_of, maturity, labels),
    )
    assert (a3.len(), neg.len()) == (2, 3)
    out = data_002(frame, as_of, maturity, a3, neg)
    assert out.status is TestStatus.PASS and out.value == 0
    assert "except 2 A3 positives and 3 recent negatives" in str(out.threshold)
    assert out.details["a3_rows_allowed"] == 2 and out.details["recent_negatives_allowed"] == 3
    out3 = data_003(frame, dev_dataset.splits, a3, neg)
    assert out3.status is TestStatus.PASS and out3.details["recent_negatives_allowed"] == 3
    # without recent negatives in the rule, the same negatives fail
    assert data_002(frame, as_of, maturity, a3).value == 3
    assert data_003(frame, dev_dataset.splits, a3).status is TestStatus.FAIL


def test_recent_negative_lookalikes_still_fail(dev_dataset: Dataset, small_run: Path) -> None:
    as_of, maturity = as_of_ms(dev_dataset, small_run), dev_dataset.maturity_days
    after = _recent(dev_dataset, as_of, 2, fraud=False).with_columns(
        event_ms=pl.when(pl.int_range(pl.len()) < 2).then(as_of + 1).otherwise(pl.col("event_ms")),
    )
    for frame, labelled in (
        (after, 0),  # created after the as-of day
        (_recent(dev_dataset, as_of, 2, fraud=False, split="valid"), 0),  # not in train
        (_recent(dev_dataset, as_of, 2, fraud=False), 2),  # a fraud label known by T
        (_recent(dev_dataset, as_of, 2), 0),  # fraud flag without a label known by T
    ):
        labels = _labels(frame, labelled, as_of)
        a3 = a3_rows(frame, as_of, maturity, labels)
        neg = recent_negative_rows(frame, as_of, maturity, labels)
        out = data_002(frame, as_of, maturity, a3, neg)
        assert out.status is TestStatus.FAIL and out.value == 2
        assert data_003(frame, dev_dataset.splits, a3, neg).status is TestStatus.FAIL


def test_data_002_and_003_allow_recent_negatives_only_when_the_rule_says_so(
    small_evidence: Evidence,
) -> None:
    ds = small_evidence.dataset
    as_of = run_start_ms(small_evidence.run_dir) + ds.as_of_day * DAY_MS
    frame = _recent(ds, as_of, 2, fraud=False)
    assert not ds.frame.head(2)["is_fraud"].any()  # no label known by T
    thresholds = load_thresholds()
    for rule, want in (
        ({}, TestStatus.FAIL),
        ({"recent_positives": True}, TestStatus.FAIL),
        ({"recent_positives": True, "recent_negatives": True}, TestStatus.PASS),
    ):
        ev = replace(
            small_evidence,
            dataset=replace(ds, frame=frame),
            artifacts=replace(
                small_evidence.artifacts,
                meta=small_evidence.artifacts.meta | {"training_rule": rule},
            ),
        )
        assert TESTS["DATA-002"].run(ev, thresholds).status is want, rule
        assert TESTS["DATA-003"].run(ev, thresholds).status is want, rule
