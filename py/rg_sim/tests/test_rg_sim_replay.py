"""Replay pacing, day selection, fault injection, collector summary and tail lines (spec 7.8)."""

import json
import time
from collections import Counter
from pathlib import Path

import jsonschema
import numpy as np
import polars as pl
import pytest
import yaml

from rg_common.contracts import CONTRACTS_DIR, load_schema
from rg_common.pacs008 import render_pacs008, xsd_validate
from rg_sim import replay as replay_module
from rg_sim.collect import summarise
from rg_sim.config import SimConfig
from rg_sim.generate import generate
from rg_sim.inject import duplicate_messages, malformed_messages
from rg_sim.replay import (
    day_counts,
    event_stream,
    label_message,
    load_run,
    payment_messages,
    plan_schedule,
    replay,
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
    assert len({name for name, _, _ in messages}) == 16  # every DLQ golden sample is used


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


def test_summarise_counts_duplicates_and_dlq() -> None:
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


def test_summarise_with_no_expected_count_reports_no_loss() -> None:
    summary = summarise([(_decision("a", 5), {})], [], expect_unique=None)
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
        "first_decided_at_wall": 1000,
        "last_decided_at_wall": 1500,
    }


def test_gaps_report_the_first_and_last_decision() -> None:
    ds = [_d(1500, "RULES_ONLY", None), _d(1000, "RULES_ONLY", None), _d(1200, "RULES_ONLY", None)]
    g = summarise(ds, [], expect_unique=3)["gaps"]
    assert (g["first_decided_at_wall"], g["last_decided_at_wall"]) == (1000, 1500)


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


def test_gaps_with_only_rules_only_decisions() -> None:
    g = summarise([_d(1000, "RULES_ONLY", None), _d(1300, "RULES_ONLY", None)], [], 2)["gaps"]
    assert g["by_model_version"] == {"rules_only": 2}
    assert (g["rules_only_between_models"], g["max_gap_ms"], g["version_switches"]) == (0, 300, 0)


def test_gaps_with_one_decision() -> None:
    g = summarise([_d(1000, "MODEL", 1)], [], expect_unique=1)["gaps"]
    assert (g["max_gap_ms"], g["version_switches"]) == (None, 0)
    assert g["first_decided_at_wall"] == g["last_decided_at_wall"] == 1000


def test_rules_only_at_the_edge_of_the_model_window_isnt_inside_it() -> None:
    """Out of order, and tied with the first and the last model decision."""
    ds = [_d(1020, "MODEL", 1), _d(1000, "RULES_ONLY", None), _d(1010, "RULES_ONLY", None),
          _d(1020, "RULES_ONLY", None), _d(1000, "MODEL", 1)]  # fmt: skip
    assert summarise(ds, [], expect_unique=5)["gaps"]["rules_only_between_models"] == 1


def test_a_model_decision_without_a_version_isnt_counted_as_a_version() -> None:
    g = summarise([_d(1000, "MODEL", None), _d(1001, "MODEL", 1)], [], expect_unique=2)["gaps"]
    assert g["by_model_version"] == {"no_version": 1, "1": 1}


def test_no_decisions_gives_none_not_zero() -> None:
    g = summarise([], [], expect_unique=None)["gaps"]
    assert g == {
        "by_model_version": {},
        "rules_only_between_models": 0,
        "max_gap_ms": None,
        "version_switches": 0,
        "first_decided_at_wall": None,
        "last_decided_at_wall": None,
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


# --- Load profiles: stepped rates, duration, stop signals, lazy day loading ------------------


def test_step_schedule_adds_rate_every_step() -> None:
    t = plan_schedule(np.zeros(1500, dtype=np.int64), None, 250, rate_step=250, step_s=2)
    assert t[499] == pytest.approx(1.996) and t[500] == pytest.approx(2.0)
    assert t[1499] == pytest.approx(3.998)
    assert np.allclose(np.diff(t[500:1500]), 1 / 500)


def test_step_schedule_caps_at_max_rate() -> None:
    n = 3000
    t = plan_schedule(np.zeros(n, dtype=np.int64), None, 250, rate_step=250, step_s=2, max_rate=500)
    assert np.allclose(np.diff(t[1500:]), 1 / 500)


def test_step_schedule_needs_max_speed() -> None:
    with pytest.raises(ValueError):
        plan_schedule(np.arange(5, dtype=np.int64), 60.0, 250, rate_step=250, step_s=2)


class FakeSender:
    delay = 0.0
    fail_after: int | None = None  # sends after which a delivery has failed
    instances: list["FakeSender"] = []

    def __init__(self, bootstrap: str, run_id: str) -> None:
        self.run_id = run_id
        self.topics: Counter[str] = Counter()
        self.failed = 0
        FakeSender.instances.append(self)

    def send(self, topic: str, key: str, value: bytes, timestamp_ms: int) -> None:
        self.topics[topic] += 1
        if self.fail_after is not None and self.topics.total() >= self.fail_after:
            self.failed = 1
        if self.delay:
            time.sleep(self.delay)

    def close(self) -> dict[str, object]:
        return {
            "produced_by_topic": dict(self.topics),
            "errors": 0,
            "first_error": None,
        }


@pytest.fixture
def fake_sender(monkeypatch: pytest.MonkeyPatch) -> type[FakeSender]:
    FakeSender.delay = 0.0
    FakeSender.fail_after = None
    FakeSender.instances = []
    monkeypatch.setattr(replay_module, "Sender", FakeSender)
    return FakeSender


@pytest.fixture
def slow_fake_sender(fake_sender: type[FakeSender]) -> type[FakeSender]:
    fake_sender.delay = 0.002
    return fake_sender


@pytest.fixture(scope="module")
def run(fraud_run_dir: Path) -> replay_module.Run:
    loaded = load_run(fraud_run_dir)
    assert loaded.payments.height > 1_000 and loaded.labels.height > 0
    return loaded


def test_the_sender_connects_before_its_first_payment(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class FakeProducer:
        def __init__(self, config: dict[str, object]) -> None:
            pass

        def __getattr__(self, name: str) -> object:
            return lambda *args, **kwargs: calls.append(name)

    monkeypatch.setattr(replay_module, "Producer", FakeProducer)
    replay_module.Sender("x", "run").send("t", "k", b"v", 0)
    assert calls == ["list_topics", "produce", "poll"]


def test_duration_stops_sending(fake_sender: type[FakeSender], run: replay_module.Run) -> None:
    result = replay(run, "x", speed=None, rate=1000, duration_s=0.05)
    assert result["produced"] == 50 and result["stopped_by"] == "duration"


def test_unlimited_replay_ends_with_end(
    fake_sender: type[FakeSender], run: replay_module.Run
) -> None:
    result = replay(run, "x", speed=None, rate=None, labels=False)
    assert result["stopped_by"] == "end" and result["produced"] == result["selected"]
    assert result["achieved_rate"] > 0 and result["elapsed_s"] >= 0


def test_stop_signal_ends_the_replay(fake_sender: type[FakeSender], run: replay_module.Run) -> None:
    calls = iter(range(10**9))
    result = replay(run, "x", speed=None, rate=None, stop=lambda: next(calls) >= 1)
    assert result["stopped_by"] == "signal" and result["produced"] <= 512


def test_a_producer_error_stops_the_replay_only_when_asked(
    fake_sender: type[FakeSender], run: replay_module.Run
) -> None:
    fake_sender.fail_after = 300
    stopped = replay(run, "x", speed=None, rate=None, labels=False, stop_on_error=True)
    assert stopped["stopped_by"] == "errors" and 300 <= stopped["produced"] <= 512
    carried_on = replay(run, "x", speed=None, rate=None, labels=False)
    assert carried_on["stopped_by"] == "end" and carried_on["produced"] == carried_on["selected"]


def test_falling_behind_stops_the_replay(
    slow_fake_sender: type[FakeSender], run: replay_module.Run
) -> None:
    result = replay(run, "x", speed=None, rate=2000, max_behind_s=0.05)
    assert result["stopped_by"] == "driver" and result["max_behind_s"] > 0.05


def test_run_id_overrides_the_header(fake_sender: type[FakeSender], run: replay_module.Run) -> None:
    replay(run, "x", speed=None, rate=None, duration_s=0.0, run_id="custom")
    assert fake_sender.instances[-1].run_id == "custom"
    result = replay(run, "x", speed=None, rate=None, duration_s=0.0)
    assert result["run_id"] == run.run_id == fake_sender.instances[-1].run_id


def test_no_labels_sends_only_payments(
    fake_sender: type[FakeSender], run: replay_module.Run
) -> None:
    result = replay(run, "x", speed=None, rate=None, labels=False)
    assert result["labels_produced"] == 0 and result["produced"] == result["selected"]


def test_on_start_gets_the_wall_clock_ms_of_time_zero(
    fake_sender: type[FakeSender], run: replay_module.Run
) -> None:
    seen: list[int] = []
    before = time.time_ns() // 1_000_000
    result = replay(run, "x", speed=None, rate=None, duration_s=0.0, on_start=seen.append)
    assert len(seen) == 1 and before <= seen[0] <= time.time_ns() // 1_000_000
    assert result["started_wall_ms"] == seen[0]


def test_last_day_is_the_day_of_the_last_payment_sent(
    fake_sender: type[FakeSender], run: replay_module.Run
) -> None:
    result = replay(run, "x", speed=None, rate=None, from_day=2, to_day=3, labels=False)
    assert result["last_day"] == 3
    assert replay(run, "x", speed=None, rate=None, duration_s=0.0)["last_day"] is None


def test_load_run_reads_only_the_selected_days(fraud_run_dir: Path) -> None:
    full = load_run(fraud_run_dir)
    part = load_run(fraud_run_dir, 4, 5)
    for whole, sliced in ((full.payments, part.payments), (full.labels, part.labels)):
        want = select_days(whole, full.start_ms, 4, 5)
        assert sliced.height == want.height > 0
        assert sliced["event_ms"].to_list() == want["event_ms"].to_list()


def test_day_counts_sum_to_the_manifest(run_dir: Path) -> None:
    counts = day_counts(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert sum(counts.values()) == manifest["counts"]["payments"]
    assert sorted(counts) == [1, 2, 3]


def test_cli_duration_accepts_seconds_and_minutes() -> None:
    from rg_sim.cli import _seconds

    assert (_seconds("90"), _seconds("120s"), _seconds("10m"), _seconds(None)) == (
        90,
        120,
        600,
        None,
    )


def test_achieved_rate_matches_the_schedule_on_a_short_run(
    fake_sender: type[FakeSender], run: replay_module.Run
) -> None:
    result = replay(run, "x", speed=None, rate=100, duration_s=0.3, labels=False)
    assert result["produced"] == 30
    # rel=0.1 is 30 ms of slack on a 0.3 s run: a busy CI runner's sleep overshoot stays inside it
    assert result["achieved_rate"] == pytest.approx(100, rel=0.1)


def test_replay_passes_the_step_arguments_to_the_schedule(
    fake_sender: type[FakeSender], run: replay_module.Run
) -> None:
    # 250/s for 0.05 s (12.5 sends), then 500/s: 38 sends before 0.1 s; a flat 250/s sends 25
    result = replay(
        run, "x", speed=None, rate=250, rate_step=250, step_s=0.05, duration_s=0.1, labels=False
    )
    assert result["stopped_by"] == "duration" and result["produced"] == 38
