"""Replay pacing, day selection, fault injection, collector summary and tail lines (spec 7.8)."""

import json
from collections import Counter
from pathlib import Path

import jsonschema
import numpy as np
import polars as pl
import pytest
import yaml

from rg_common.contracts import CONTRACTS_DIR, load_schema
from rg_common.pacs008 import render_pacs008, xsd_validate
from rg_sim.collect import summarise
from rg_sim.config import SimConfig
from rg_sim.generate import generate
from rg_sim.inject import duplicate_messages, malformed_messages
from rg_sim.replay import (
    event_stream,
    label_message,
    load_run,
    payment_messages,
    plan_schedule,
    select_days,
)
from rg_sim.tail import format_decision

SMALL = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
SMALL.update({"seed": 11, "days": 3})
SMALL["accounts"].update({"retail": 150, "business": 20, "new_accounts_per_day": 1})


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("runs") / "replay-small"
    generate(SimConfig.model_validate(SMALL), out)
    return out


def test_schedule_respects_speed() -> None:
    offsets = plan_schedule(np.array([0, 60_000, 120_000]), speed=60.0, rate=None)
    assert offsets.tolist() == pytest.approx([0.0, 1.0, 2.0])


def test_schedule_rate_cap_spaces_sends() -> None:
    offsets = plan_schedule(np.zeros(5, dtype=np.int64), speed=60.0, rate=2.0)
    assert offsets.tolist() == pytest.approx([0.0, 0.5, 1.0, 1.5, 2.0])


def test_schedule_max_speed_is_all_zero() -> None:
    offsets = plan_schedule(np.array([0, 5_000, 9_000]), speed=None, rate=None)
    assert offsets.tolist() == [0.0, 0.0, 0.0]


def test_schedule_rate_cap_never_sends_early_or_out_of_order() -> None:
    event_ms = np.array([0, 0, 0, 10_000, 10_000])
    offsets = plan_schedule(event_ms, speed=1.0, rate=1.0)
    assert offsets.tolist() == pytest.approx([0.0, 1.0, 2.0, 10.0, 11.0])
    assert (np.diff(offsets) >= 0).all()


def test_select_days_is_one_based_and_inclusive(run_dir: Path) -> None:
    run = load_run(run_dir)
    day_ms = 86_400_000
    second = select_days(run.payments, run.start_ms, from_day=2, to_day=2)
    assert second.height > 0
    assert second["event_ms"].min() >= run.start_ms + day_ms  # type: ignore[operator]
    assert second["event_ms"].max() < run.start_ms + 2 * day_ms  # type: ignore[operator]
    everything = select_days(run.payments, run.start_ms, from_day=None, to_day=None)
    assert everything.height == run.payments.height


def test_payment_messages_are_valid_pacs008_keyed_by_debtor_at_event_time(run_dir: Path) -> None:
    run = load_run(run_dir)
    messages = list(payment_messages(run.payments.head(20)))
    assert len(messages) == 20
    for (key, value, timestamp_ms), row in zip(
        messages, run.payments.head(20).iter_rows(named=True), strict=True
    ):
        assert key == row["debtor_account"]
        assert timestamp_ms == row["event_ms"]
        assert xsd_validate(value) == []


def test_duplicates_are_byte_identical_resends_of_the_first_payments(run_dir: Path) -> None:
    run = load_run(run_dir)
    originals = list(payment_messages(run.payments.head(7)))
    assert duplicate_messages(run, 7) == originals


def test_malformed_messages_cycle_every_dlq_sample_with_expected_codes() -> None:
    messages = malformed_messages(40)
    assert len(messages) == 40
    codes = Counter(code for _, _, code in messages)
    assert sum(codes.values()) == 40
    assert set(codes) == {
        "XSD_INVALID",
        "PARSE_ERROR",
        "UNSUPPORTED_CURRENCY",
        "MISSING_UETR",
        "BAD_UETR_FORMAT",
    }
    assert len({name for name, _, _ in messages}) == 15  # every DLQ golden sample is used


def _decision(uetr: str, decided_at: int, decision: str = "ALLOW") -> dict[str, object]:
    return {
        "uetr": uetr,
        "decision": decision,
        "decided_at_wall": decided_at,
        "event_time": "2027-01-04T08:15:02.120Z",
        "amount_cents": 125_000,
        "rules_fired": [],
        "reasons": [],
        "mode": "RULES_ONLY",
    }


def test_summarise_counts_duplicates_dlq_and_latency() -> None:
    decisions = [
        (_decision("a", 1_010), {"rg-sent-at": "1000"}),
        (_decision("b", 1_020), {"rg-sent-at": "1000"}),
        (_decision("b", 1_030), {"rg-sent-at": "1000"}),
        (_decision("c", 1_100), {}),
    ]
    dlq: list[tuple[dict[str, object], dict[str, str]]] = [
        ({"error_code": "PARSE_ERROR"}, {}),
        ({"error_code": "XSD_INVALID"}, {}),
        ({"error_code": "PARSE_ERROR"}, {}),
    ]
    summary = summarise(decisions, dlq, expect_unique=4)
    assert summary["decisions_total"] == 4
    assert summary["unique_uetrs"] == 3
    assert summary["duplicate_decisions"] == 1
    assert summary["lost"] == 1
    assert summary["dlq_total"] == 3
    assert summary["dlq_by_code"] == {"PARSE_ERROR": 2, "XSD_INVALID": 1}
    assert summary["decisions_by_outcome"] == {"ALLOW": 4}
    assert summary["latency_ms"]["count"] == 3
    assert summary["latency_ms"]["p50"] == pytest.approx(20.0)
    assert summary["latency_ms"]["p99"] == pytest.approx(29.8)


def test_summarise_with_no_latency_headers_reports_none() -> None:
    summary = summarise([(_decision("a", 5), {})], [], expect_unique=None)
    assert summary["latency_ms"] is None
    assert summary["lost"] is None


def _d(at: int, mode: str, version: int | None) -> tuple[dict[str, object], dict[str, str]]:
    return _decision(f"u{at}", at) | {"mode": mode, "model_version": version}, {}


def test_gaps_on_known_decisions() -> None:
    ds = [_d(1000, "MODEL", 1), _d(1010, "MODEL", 1), _d(1020, "MODEL", 2), _d(1500, "MODEL", 2)]
    g = summarise(ds, [], expect_unique=4)["gaps"]
    assert g == {
        "by_model_version": {"1": 2, "2": 2},
        "rules_only_between_models": 0,
        "max_gap_ms": 480,
        "version_switches": 1,
    }


def test_rules_only_inside_the_model_window_is_counted() -> None:
    ds = [
        _d(900, "RULES_ONLY", None),
        _d(1000, "MODEL", 1),
        _d(1010, "RULES_ONLY", None),
        _d(1020, "MODEL", 2),
        _d(1100, "RULES_ONLY", None),
    ]
    g = summarise(ds, [], expect_unique=5)["gaps"]
    assert g["rules_only_between_models"] == 1
    assert g["by_model_version"] == {"rules_only": 3, "1": 1, "2": 1}
    assert g["version_switches"] == 4  # rules_only, 1, rules_only, 2, rules_only


def test_no_decisions_gives_none_not_zero() -> None:
    g = summarise([], [], expect_unique=None)["gaps"]
    assert g == {
        "by_model_version": {},
        "rules_only_between_models": 0,
        "max_gap_ms": None,
        "version_switches": 0,
    }


def test_format_decision_line() -> None:
    line = format_decision(
        _decision("8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f", 0, "HOLD")
        | {"amount_cents": 1_250_000, "rules_fired": ["R005"], "reasons": ["FAIL_SAFE_REVIEW"]}
    )
    assert line.split() == [
        "2027-01-04",
        "08:15",
        "8a1f7c3e",
        "HOLD",
        "$12,500.00",
        "R005",
        "FAIL_SAFE_REVIEW",
        "RULES_ONLY",
    ]


def test_render_matches_replay_bytes(run_dir: Path) -> None:
    """Replay must send exactly what the writer renders (no re-serialisation drift)."""
    from rg_common.models import PaymentEvent
    from rg_sim.generate import PAYMENT_EVENT_COLUMNS

    run = load_run(run_dir)
    row = run.payments.head(1).select(PAYMENT_EVENT_COLUMNS).row(0, named=True)
    (_, value, _) = next(iter(payment_messages(run.payments.head(1))))
    assert value == render_pacs008(PaymentEvent.model_validate(row))


# --- Labels in the replay stream (spec 7.8) ------------------------------------------------


@pytest.fixture(scope="module")
def fraud_run_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    raw = yaml.safe_load(yaml.safe_dump(SMALL))
    raw.update({"days": 12, "seed": 13})
    raw["accounts"].update({"retail": 400, "business": 40, "new_accounts_per_day": 4})
    raw["fraud"].update({"ato_monthly_prob": 0.3, "app_scam_monthly_prob": 0.3})
    raw["fraud"]["report_delay_days_median"] = {
        "ATO": 1,
        "APP_SCAM": 1,
        "MULE": 1,
        "STRUCTURING": 1,
    }
    out = tmp_path_factory.mktemp("runs") / "replay-fraud"
    generate(SimConfig.model_validate(raw), out)
    return out


def test_replay_merges_labels_in_event_time_order(fraud_run_dir: Path) -> None:
    stream = event_stream(load_run(fraud_run_dir), from_day=None, to_day=None)
    keys = stream.select("time_ms", "uetr").rows()
    assert keys == sorted(keys)
    kinds = set(stream["kind"].to_list())
    assert kinds == {"payment", "label"}


def test_labels_outside_requested_days_not_sent(fraud_run_dir: Path) -> None:
    run = load_run(fraud_run_dir)
    stream = event_stream(run, from_day=4, to_day=5)
    days = (stream["time_ms"] - run.start_ms) // 86_400_000 + 1
    assert days.min() >= 4 and days.max() <= 5  # type: ignore[operator]
    assert stream.filter(pl.col("kind") == "label").height > 0


def test_label_message_is_label_v1_keyed_by_uetr_at_labelled_time(fraud_run_dir: Path) -> None:
    run = load_run(fraud_run_dir)
    row = run.labels.row(0, named=True)
    key, value, timestamp_ms = label_message(row)
    body = json.loads(value)
    jsonschema.Draft202012Validator(load_schema("label")).validate(body)
    assert key == body["uetr"] == row["uetr"]
    assert timestamp_ms == row["event_ms"]


def test_format_decision_line_shows_the_model_score_and_version() -> None:
    line = format_decision(
        _decision("8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f", 0, "HOLD")
        | {
            "amount_cents": 1_250_000,
            "rules_fired": [],
            "reasons": ["NEW_PAYEE"],
            "mode": "MODEL",
            "score": 0.07314,
            "model_name": "fraud_gbm",
            "model_version": 4,
        }
    )
    assert line.split()[-4:] == ["NEW_PAYEE", "0.0731", "fraud_gbm:v4", "MODEL"]
