"""DATA-001 to DATA-005 (spec 10.6). Each takes the pieces it checks, so a fixture can call it
without a full Evidence; the registered wrapper pulls them from the Evidence."""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import polars as pl

import rg_credit
import rg_train
from rg_common.features import FeatureSpec
from rg_common.inventory import TestStatus
from rg_credit.freddie import PERFORMANCE_COLUMNS
from rg_train.dataset import Splits
from rg_train.labels import DAY_MS, epoch_ms, run_start_ms
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test

GROUND_TRUTH = re.compile(r"\bgt_")  # as in the isolation test (test_rg_common_gt_isolation.py)
# Named on purpose, by path in the package: honesty computes the ground-truth numbers and checks
# names the prefix to reject it; neither is reached from training.
TRAINING_CODE_EXEMPT = {"honesty.py", "checks.py"}


def _verdict(failed: bool, value: float | None, threshold: str, **details: Any) -> Outcome:
    return Outcome(TestStatus.FAIL if failed else TestStatus.PASS, value, threshold, details)


def _no_rows(threshold: str) -> Outcome:
    """FAIL, not NA: an empty dataset is a data defect, and NA would open no finding."""
    return Outcome(TestStatus.FAIL, None, threshold, {"reason": "dataset has no rows"})


def data_001(frame: pl.DataFrame, spec: FeatureSpec) -> Outcome:
    """Null share at most null_rate_max; for a feature with a declared sentinel_rate, the share
    of rows at missing_value inside that range."""
    if frame.height == 0:
        return _no_rows("every rate in its declared range")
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


def _immature_train(as_of_ms: int, maturity_days: int) -> pl.Expr:
    """Train-split rows created after as-of minus maturity, by the as-of time."""
    cutoff = as_of_ms - maturity_days * DAY_MS
    return (pl.col("split") == "train") & pl.col("event_ms").is_between(cutoff, as_of_ms, "right")


def a3_rows(
    frame: pl.DataFrame, as_of_ms: int, maturity_days: int, fraud_labels: pl.DataFrame
) -> pl.Series:
    """UETRs of the rows the M8 A3 training rule adds (recent_positives): train-split payments
    created after as-of minus maturity, by the as-of time, with a fraud label known by then.
    fraud_labels: uetr and labelled_ms of the run's fraud labels."""
    known = fraud_labels.filter(pl.col("labelled_ms") <= as_of_ms)["uetr"]
    return frame.filter(
        _immature_train(as_of_ms, maturity_days)
        & pl.col("is_fraud")
        & pl.col("uetr").is_in(known.implode())
    )["uetr"]


def recent_negative_rows(
    frame: pl.DataFrame, as_of_ms: int, maturity_days: int, fraud_labels: pl.DataFrame
) -> pl.Series:
    """UETRs of the rows the M8 A8 training rule adds (recent_negatives): train-split payments
    created after as-of minus maturity, by the as-of time, not fraud and with no fraud label known
    by then."""
    known = fraud_labels.filter(pl.col("labelled_ms") <= as_of_ms)["uetr"]
    return frame.filter(
        _immature_train(as_of_ms, maturity_days)
        & ~pl.col("is_fraud")
        & ~pl.col("uetr").is_in(known.implode())
    )["uetr"]


def _allowance(
    frame: pl.DataFrame, a3: pl.Series | None, negatives: pl.Series | None
) -> tuple[pl.Series | None, str, dict[str, Any]]:
    """The allowed UETRs, the threshold's exception clause and the details, for the training
    rule's A3 positives and A8 recent negatives that are in frame."""
    if a3 is None:
        return None, "", {}
    n = frame.filter(pl.col("uetr").is_in(a3.implode())).height
    if negatives is None:
        note = (
            f"M8 A3 deviation: {n} labelled recent fraud rows in train allowed, as the "
            "version's training_rule (recent_positives) declares (ADR-011)"
        )
        return a3, f", except {n} A3 rows", {"a3_rows_allowed": n, "reason": note}
    m = frame.filter(pl.col("uetr").is_in(negatives.implode())).height
    note = (
        f"M8 A3/A8 deviation: {n} labelled recent fraud rows and {m} recent rows with no fraud "
        "label known by the as-of day (negatives) in train allowed, as the version's "
        "training_rule (recent_positives, recent_negatives) declares (ADR-011)"
    )
    return (
        pl.concat([a3, negatives]),
        f", except {n} A3 positives and {m} recent negatives",
        {"a3_rows_allowed": n, "recent_negatives_allowed": m, "reason": note},
    )  # fmt: skip


def data_002(
    frame: pl.DataFrame,
    as_of_ms: int,
    maturity_days: int,
    allowed: pl.Series | None = None,
    negatives: pl.Series | None = None,
) -> Outcome:
    """allowed: the A3 rows (a3_rows) when the version's training rule declares them; negatives:
    the A8 rows (recent_negative_rows) when it declares those too. Any other row created after
    as-of minus maturity still fails."""
    if frame.height == 0:
        return _no_rows("no row created after as-of minus maturity")
    cutoff = as_of_ms - maturity_days * DAY_MS
    late = frame.filter(pl.col("event_ms") > cutoff)
    ok, clause, details = _allowance(late, allowed, negatives)
    bad = late.height if ok is None else late.filter(~pl.col("uetr").is_in(ok.implode())).height
    return _verdict(bad > 0, bad, f"no row created after as-of minus maturity{clause}",
                    cutoff_ms=cutoff, **details)  # fmt: skip


def data_003(
    frame: pl.DataFrame,
    splits: Splits,
    allowed: pl.Series | None = None,
    negatives: pl.Series | None = None,
) -> Outcome:
    """Windows run warm-up, train, valid, test with no overlap, every row sits inside its split's
    days, and every row has a known split. allowed and negatives: the A3 and A8 rows (as in
    data_002), which sit in train after its last day and are left out of the day check only."""
    if frame.height == 0:
        return _no_rows("windows disjoint and in time order")
    ok, clause, details = _allowance(frame, allowed, negatives)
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
        if ok is not None and name == "train":
            rows = rows.filter(~pl.col("uetr").is_in(ok.implode()))
        stray = rows.filter(~pl.col("day").is_between(first, last)).height
        if stray:
            problems.append(f"{stray} {name} rows outside days {first}-{last}")
    unknown = frame.filter(~pl.col("split").is_in(list(ranges))).height
    if unknown:
        problems.append(f"{unknown} rows have no split")
    return _verdict(bool(problems), len(problems), f"windows disjoint and in time order{clause}",
                    problems=problems, **details)  # fmt: skip


def data_004(frame: pl.DataFrame, noun: str = "UETR") -> Outcome:
    if frame.height == 0:
        return _no_rows(f"no duplicate {noun}")
    surplus = frame.height - frame["uetr"].n_unique()  # rows beyond the first of each UETR
    return _verdict(surplus > 0, surplus, f"no duplicate {noun}", surplus_rows=surplus)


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
        if path.relative_to(root).as_posix() not in TRAINING_CODE_EXEMPT
        for n, line in enumerate(path.read_text().splitlines(), start=1)
        if GROUND_TRUTH.search(line)
    ]
    columns = [c for c in frame.columns if GROUND_TRUTH.match(c)]
    return _verdict(
        bool(code or columns), len(code) + len(columns), "no ground-truth reference",
        code=code, columns=columns, scanned=str(root), version_git_commit=git_commit,
        note="static check of the rg_train code installed with the workbench, which can differ "
        "from the version's git_commit",
    )  # fmt: skip


@suite_test("DATA-001")
def _data_001(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return data_001(ev.dataset.frame, ev.dataset.spec)


def _allowed(ev: Evidence) -> tuple[pl.Series | None, pl.Series | None]:
    """The A3 rows when the version's recorded training rule declares recent_positives, and the
    A8 rows when it also declares recent_negatives (old metas without the key: none)."""
    rule = ev.artifacts.meta.get("training_rule", {})
    if not rule.get("recent_positives"):
        return None, None
    ds = ev.dataset
    labels = pl.read_parquet(
        ev.run_dir / "labels.parquet", columns=["uetr", "is_fraud", "labelled_at"]
    )
    fraud = labels.filter("is_fraud").select("uetr", labelled_ms=epoch_ms("labelled_at"))
    as_of_ms = run_start_ms(ev.run_dir) + ds.as_of_day * DAY_MS
    a3 = a3_rows(ds.frame, as_of_ms, ds.maturity_days, fraud)
    if not rule.get("recent_negatives"):
        return a3, None
    return a3, recent_negative_rows(ds.frame, as_of_ms, ds.maturity_days, fraud)


@suite_test("DATA-002")
def _data_002(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    ds = ev.dataset
    as_of_ms = run_start_ms(ev.run_dir) + ds.as_of_day * DAY_MS
    return data_002(ds.frame, as_of_ms, ds.maturity_days, *_allowed(ev))


@suite_test("DATA-003")
def _data_003(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return data_003(ev.dataset.frame, ev.dataset.splits, *_allowed(ev))


@suite_test("DATA-004")
def _data_004(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return data_004(ev.dataset.frame, "loan" if ev.domain == "credit" else "UETR")


@suite_test("DATA-005")
def _data_005(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    out = data_005(ev.dataset.frame, git_commit=ev.artifacts.meta.get("git_commit"))
    return _credit_leaks(ev, out) if ev.domain == "credit" else out


def _credit_leaks(ev: Evidence, trainer: Outcome) -> Outcome:
    """The same check over rg_credit's code, and no column of the monthly performance file: what
    happened to a loan after it was made."""
    credit = data_005(ev.dataset.frame, Path(rg_credit.__file__).parent)
    code = trainer.details["code"] + credit.details["code"]
    columns = trainer.details["columns"] + [
        c for c in ev.dataset.frame.columns if c in PERFORMANCE_COLUMNS
    ]
    return _verdict(
        bool(code or columns), len(code) + len(columns),
        "no ground-truth reference and no monthly performance column",
        **trainer.details | {
            "code": code, "columns": columns,
            "scanned": [trainer.details["scanned"], credit.details["scanned"]],
            "note": "static check of the rg_train and rg_credit code installed with the "
            "workbench, which can differ from the version's git_commit",
        },
    )  # fmt: skip
