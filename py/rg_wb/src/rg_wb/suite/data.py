"""DATA-001 to DATA-005 (spec 10.6). Each takes the pieces it checks, so a fixture can call it
without a full Evidence; the registered wrapper pulls them from the Evidence."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import polars as pl

import rg_train
from rg_common.features import FeatureSpec, load_feature_spec
from rg_common.inventory import TestStatus
from rg_train.dataset import Splits
from rg_train.labels import DAY_MS, run_start_ms
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test

GROUND_TRUTH_PREFIX = "gt_"
# Named on purpose: honesty computes the ground-truth numbers and checks names the prefix to
# reject it; neither is reached from training.
TRAINING_CODE_EXEMPT = {"honesty.py", "checks.py"}


def _verdict(failed: bool, value: float | None, threshold: str, **details: Any) -> Outcome:
    return Outcome(TestStatus.FAIL if failed else TestStatus.PASS, value, threshold, details)


def data_001(frame: pl.DataFrame, spec: FeatureSpec) -> Outcome:
    """Null share at most null_rate_max; for a feature with a declared sentinel_rate, the share
    of rows at missing_value inside that range."""
    if frame.height == 0:
        # FAIL, not NA: an empty dataset is a data defect, and NA would open no finding.
        return Outcome(
            TestStatus.FAIL,
            None,
            "every rate in its declared range",
            {"reason": "dataset has no rows"},
        )
    out_of_range: dict[str, str] = {}
    for f in spec.features:
        col = frame[f.name].cast(pl.Float64)
        null_rate = float((col.is_null() | col.is_nan()).mean())  # type: ignore[arg-type]
        if null_rate > f.null_rate_max:
            out_of_range[f.name] = f"null rate {null_rate:.4g} > {f.null_rate_max}"
        if f.sentinel_rate is not None and f.missing_value is not None:
            rate = float((col == f.missing_value).mean())  # type: ignore[arg-type]
            low, high = f.sentinel_rate
            if not low <= rate <= high:
                out_of_range[f.name] = f"sentinel rate {rate:.4g} outside [{low}, {high}]"
    return _verdict(
        bool(out_of_range), len(out_of_range), "every rate in its declared range",
        out_of_range=out_of_range,
    )  # fmt: skip


def data_002(frame: pl.DataFrame, as_of_ms: int, maturity_days: int) -> Outcome:
    cutoff = as_of_ms - maturity_days * DAY_MS
    late = frame.filter(pl.col("event_ms") > cutoff).height
    return _verdict(late > 0, late, "no row created after as-of minus maturity", cutoff_ms=cutoff)


def data_003(frame: pl.DataFrame, splits: Splits) -> Outcome:
    """Windows run warm-up, train, valid, test with no overlap, every row sits inside its split's
    days, and every row has a known split."""
    ranges = {"train": splits.train, "valid": splits.valid, "test": splits.test}
    problems = []
    if (
        any(first > last for first, last in ranges.values())
        or splits.warmup_days >= splits.train[0]
        or splits.train[1] >= splits.valid[0]
        or splits.valid[1] >= splits.test[0]
    ):
        problems.append(f"splits overlap or are out of order: {splits}")
    for name, (first, last) in ranges.items():
        rows = frame.filter(pl.col("split") == name)
        stray = rows.filter(~pl.col("day").is_between(first, last)).height
        if stray:
            problems.append(f"{stray} {name} rows outside days {first}-{last}")
    unknown = frame.filter(~pl.col("split").is_in(list(ranges))).height
    if unknown:
        problems.append(f"{unknown} rows have no split")
    return _verdict(bool(problems), len(problems), "windows disjoint and in time order",
                    problems=problems)  # fmt: skip


def data_004(frame: pl.DataFrame) -> Outcome:
    surplus = frame.height - frame["uetr"].n_unique()  # rows beyond the first of each UETR
    return _verdict(surplus > 0, surplus, "no duplicate UETR", surplus_rows=surplus)


def data_005(
    frame: pl.DataFrame, code_dir: Path | None = None, git_commit: str | None = None
) -> Outcome:
    """Static check of the training code (every .py under code_dir, the rg_train package by
    default, less the exempt modules) plus a check of the dataset's columns. The default scans
    the rg_train installed with the workbench, not the version's git_commit, and the details say
    so."""
    root = code_dir or Path(rg_train.__file__).parent
    code = [
        f"{path.relative_to(root).as_posix()}:{n}"
        for path in sorted(root.rglob("*.py"))
        if path.name not in TRAINING_CODE_EXEMPT
        for n, line in enumerate(path.read_text().splitlines(), start=1)
        if GROUND_TRUTH_PREFIX in line
    ]
    columns = [c for c in frame.columns if c.startswith(GROUND_TRUTH_PREFIX)]
    return _verdict(
        bool(code or columns), len(code) + len(columns), "no ground-truth reference",
        code=code, columns=columns, scanned=str(root), version_git_commit=git_commit,
        note="static check of the rg_train code installed with the workbench, which can differ "
        "from the version's git_commit",
    )  # fmt: skip


@suite_test("DATA-001")
def _data_001(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return data_001(ev.dataset.frame, load_feature_spec())


@suite_test("DATA-002")
def _data_002(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    ds = ev.dataset
    as_of_ms = run_start_ms(ev.run_dir) + ds.as_of_day * DAY_MS
    return data_002(ds.frame, as_of_ms, ds.maturity_days)


@suite_test("DATA-003")
def _data_003(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return data_003(ev.dataset.frame, ev.dataset.splits)


@suite_test("DATA-004")
def _data_004(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return data_004(ev.dataset.frame)


@suite_test("DATA-005")
def _data_005(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return data_005(ev.dataset.frame, git_commit=ev.artifacts.meta.get("git_commit"))
