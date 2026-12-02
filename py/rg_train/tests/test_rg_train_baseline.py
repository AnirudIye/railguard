"""Matured labels (plan D6) and the rules-only baseline (spec 8.5) on a hand-built world."""

import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest
from typer.testing import CliRunner

from rg_train.baseline import rules_only_baseline
from rg_train.cli import app
from rg_train.honesty import ground_truth_summary
from rg_train.labels import matured

S = 1_799_020_800_000  # 2027-01-04T00:00:00Z, the run start
H, DAY = 3_600_000, 86_400_000
LABELS_SCHEMA = {
    "uetr": pl.String,
    "is_fraud": pl.Boolean,
    "fraud_type": pl.String,
    "labelled_at": pl.String,
    "source": pl.String,
}


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def uetr(i: int) -> str:
    return f"00000000-0000-4000-8000-{i:012d}"


def labels(rows: list[tuple[str, int]]) -> pl.DataFrame:
    return pl.DataFrame(
        [(u, True, "ATO", iso(t), "CUSTOMER_REPORT") for u, t in rows],
        schema=LABELS_SCHEMA,
        orient="row",
    )


def test_maturity_boundary_exactly_30_days() -> None:
    as_of = S + 60 * DAY
    payments = pl.DataFrame(
        {
            "uetr": [uetr(1), uetr(2)],
            "created_at": [iso(as_of - 30 * DAY), iso(as_of - 30 * DAY + 1)],
        }
    )
    out = matured(payments, labels([]), S, as_of_day=60)
    assert out["uetr"].to_list() == [uetr(1)]  # 30 days minus 1 ms isn't matured yet


def test_label_after_as_of_counts_as_legit() -> None:
    as_of = S + 60 * DAY
    payments = pl.DataFrame({"uetr": [uetr(1), uetr(2)], "created_at": [iso(S), iso(S + 1)]})
    out = matured(payments, labels([(uetr(1), as_of), (uetr(2), as_of + 1)]), S, as_of_day=60)
    assert out.to_dicts() == [
        {"uetr": uetr(1), "is_fraud": True},  # labelled exactly at T: known
        {"uetr": uetr(2), "is_fraud": False},  # labelled 1 ms after T: not known yet
    ]


ACCOUNTS = {k: f"CA-90{i}-00000000000{i}" for i, k in enumerate("ABCDEF", start=1)}
# (debtor, creditor, cents, ms after start, fraud). Expected rules from the reference features:
WORLD = [
    ("A", "B", 10_000, 1 * H, False),  # $100: nothing fires
    ("A", "C", 200_000, 2 * H, True),  # A is 1 hour old and pays $2,000: R003, caught
    ("D", "E", 150_000, 3 * H, False),  # D is brand new and pays $1,500: R003, false positive
    ("A", "F", 600_000, 5 * DAY, False),  # $6,000 to a new payee: R001, false positive
    ("B", "A", 5_000, 6 * DAY, True),  # $50, nothing fires: missed fraud
    ("E", "A", 30_000, 10 * DAY, False),  # $300: nothing fires
]


def write_world(run_dir: Path, *, with_gt: bool) -> None:
    rows = [
        {
            "uetr": uetr(i),
            "msg_id": f"RGSIM-{i}",
            "created_at": iso(S + t),
            "amount_cents": cents,
            "debtor_account": ACCOUNTS[d],
            "debtor_agent": ACCOUNTS[d][3:6],
            "creditor_account": ACCOUNTS[c],
            "creditor_agent": ACCOUNTS[c][3:6],
            "remittance_text": None,
        }
        | ({"gt_is_fraud": fraud, "gt_fraud_type": "ATO" if fraud else None} if with_gt else {})
        for i, (d, c, cents, t, fraud) in enumerate(WORLD, start=1)
    ]
    run_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(rows).write_parquet(run_dir / "payments.parquet")
    labels([(uetr(2), S + 20 * DAY), (uetr(5), S + 40 * DAY)]).write_parquet(
        run_dir / "labels.parquet"
    )
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": "unit", "start": "2027-01-04T00:00:00+00:00", "days": 30})
    )


EXPECTED = {
    "as_of_day": 60,
    "n_matured": 6,
    "n_fraud_known": 2,
    "hold_rate": 0.5,
    "precision": pytest.approx(1 / 3),
    "recall": 0.5,
    "value_detection_rate": pytest.approx(200_000 / 205_000),
    "fired_by_rule": {"R001": 1, "R002": 0, "R003": 2, "R004": 0},
}


def test_baseline_metrics_on_a_hand_built_world(tmp_path: Path) -> None:
    write_world(tmp_path, with_gt=True)
    assert rules_only_baseline(tmp_path, as_of_day=60) == EXPECTED


def test_baseline_never_reads_gt_columns(tmp_path: Path) -> None:
    write_world(tmp_path, with_gt=False)
    assert rules_only_baseline(tmp_path, as_of_day=60) == EXPECTED


def test_baseline_counts_only_matured_payments(tmp_path: Path) -> None:
    write_world(tmp_path, with_gt=True)
    out = rules_only_baseline(tmp_path, as_of_day=34)  # matured: created by day 4, payments 1-3
    assert out["n_matured"] == 3
    assert out["fired_by_rule"] == {"R001": 0, "R002": 0, "R003": 2, "R004": 0}


def test_honesty_reports_ground_truth_recall_and_unreported_share(tmp_path: Path) -> None:
    write_world(tmp_path, with_gt=True)
    out = ground_truth_summary(tmp_path, as_of_day=37, uetrs_held=[uetr(2), uetr(3), uetr(4)])
    assert out["note"] == "ground truth: information a real bank would not have"
    assert out["n_fraud"] == 2
    assert out["recall"] == 0.5
    # all six are matured by day 37, but payment 5's label only arrives on day 40
    assert out["by_type"] == {"ATO": {"payments": 2, "unreported_share": 0.5, "recall": 0.5}}


def test_baseline_command_prints_the_baseline_and_ground_truth_numbers(tmp_path: Path) -> None:
    write_world(tmp_path, with_gt=True)
    result = CliRunner().invoke(app, ["baseline", "--run", str(tmp_path), "--as-of-day", "60"])
    assert result.exit_code == 0, result.output
    out = json.loads(result.output)
    assert {"as_of_day": out["as_of_day"]} | out["baseline"] == EXPECTED
    assert out["honesty"]["note"] == "ground truth: information a real bank would not have"
    assert out["honesty"]["n_fraud"] == 2


def test_baseline_command_rejects_a_missing_run_folder(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app, ["baseline", "--run", str(tmp_path / "nope"), "--as-of-day", "60"]
    )
    assert result.exit_code == 2
