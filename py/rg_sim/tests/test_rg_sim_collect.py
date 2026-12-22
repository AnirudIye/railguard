"""Live collector: host-clock latency, step judgments, the pushed histogram (plan D1-D3, D6)."""

import json
import logging
import multiprocessing
import subprocess
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from rg_sim import collect
from rg_sim.collect import (
    DECISIONS_TOPIC,
    DLQ_TOPIC,
    LatencyBook,
    LiveCollector,
    decided_around,
    summarise,
    vm_clock_skew,
)


def test_latency_is_receipt_minus_sent() -> None:
    book = LatencyBook()
    book.start(1_000)
    book.add("u1", sent_ms=1_000, receipt_ms=1_042, label="7")
    assert book.summary()["latency_ms"]["p50"] == 42


def test_percentiles_are_exact_nearest_rank() -> None:
    book = LatencyBook()
    book.start(0)
    for i in range(1, 1001):
        book.add(f"u{i}", sent_ms=0, receipt_ms=i, label="rules_only")
    lat = book.summary()["latency_ms"]
    assert (lat["p50"], lat["p99"], lat["max"]) == (500, 990, 1000)
    assert lat["p999"] == 999  # rank ceil(0.999 * 1000); percentile(..., 99.9) floats to 1000


def test_counts_duplicates_by_uetr() -> None:
    book = LatencyBook()
    book.start(0)
    book.add("u1", sent_ms=0, receipt_ms=5, label="7")
    book.add("u1", sent_ms=0, receipt_ms=6, label="7")
    summary = book.summary()
    assert (summary["decisions"], summary["unique_uetrs"]) == (2, 1)
    assert summary["duplicate_decisions"] == 1
    assert summary["by_label"] == {"7": 2}


def test_histogram_is_counts_per_ms() -> None:
    book = LatencyBook()
    book.start(0)
    for i, latency in enumerate((5, 5, 7)):
        book.add(f"u{i}", sent_ms=100, receipt_ms=100 + latency, label="rules_only")
    assert book.summary()["latency_ms"]["histogram"] == {5: 2, 7: 1}


def test_unreceived_payments_count_as_slow() -> None:
    book = LatencyBook(step_s=1.0, step_rates=[100])
    book.start(0)
    for i in range(98):  # 98 of 100 arrive, all in 5 ms
        book.add(f"u{i}", sent_ms=i * 10, receipt_ms=i * 10 + 5, label="rules_only")
    assert book.judge(0, now_ms=1_100, threshold_ms=250) is None
    assert book.judge(0, now_ms=1_250, threshold_ms=250) is True


def test_a_step_passes_when_its_p99_is_under_the_threshold() -> None:
    book = LatencyBook(step_s=1.0, step_rates=[100])
    book.start(0)
    for i in range(100):
        book.add(f"u{i}", sent_ms=i * 10, receipt_ms=i * 10 + 5, label="rules_only")
    assert book.judge(0, now_ms=1_250, threshold_ms=250) is False


def _fill_step(book: LatencyBook, k: int, rate: int, latency_ms: int, count: int) -> None:
    for i in range(count):
        sent = k * 1_000 + i * 1_000 // rate
        book.add(f"s{k}-{i}", sent_ms=sent, receipt_ms=sent + latency_ms, label="rules_only")


def test_knee_is_the_last_step_that_passed() -> None:
    book = LatencyBook(step_s=1.0, step_rates=[250, 500, 750])
    book.start(0)
    for k, (rate, latency) in enumerate(((250, 5), (500, 20), (750, 300))):
        _fill_step(book, k, rate, latency, rate)
        book.judge(k, now_ms=(k + 1) * 1_000 + 250, threshold_ms=250)
    summary = book.summary()
    assert [s["verdict"] for s in summary["steps"]] == ["passed", "passed", "failed"]
    assert summary["steps"][1] | {"verdict": None} == {
        "rate": 500,
        "expected": 500,
        "received": 500,
        "p50": 20,
        "p99": 20,
        "verdict": None,
    }
    assert summary["knee_rate"] == 500


def test_a_step_the_replay_ended_inside_is_partial_and_later_ones_unjudged() -> None:
    book = LatencyBook(step_s=1.0, step_rates=[100, 200, 300])
    book.start(0)
    _fill_step(book, 0, 100, 5, 100)
    _fill_step(book, 1, 200, 5, 50)  # the replay stopped a quarter into step 1
    book.end(1_250)
    assert book.judge(0, now_ms=9_000, threshold_ms=250) is False
    assert book.judge(1, now_ms=9_000, threshold_ms=250) is None
    summary = book.summary()
    assert [s["verdict"] for s in summary["steps"]] == ["passed", "partial", "unjudged"]
    assert summary["knee_rate"] == 100


class _Message:
    def __init__(
        self, topic: str, value: dict[str, Any] | None, run_id: str = "r", sent: int | None = None
    ) -> None:
        self._topic = topic
        self._value = None if value is None else json.dumps(value).encode()
        self._headers = [("rg-run-id", run_id.encode())]
        if sent is not None:
            self._headers.append(("rg-sent-at", str(sent).encode()))

    def topic(self) -> str:
        return self._topic

    def value(self) -> bytes | None:
        return self._value

    def headers(self) -> list[tuple[str, bytes]]:
        return self._headers

    def error(self) -> None:
        return None


class _Consumer:
    """Hands out its messages: one from poll, the rest from a non-blocking consume."""

    def __init__(self, messages: list[_Message]) -> None:
        self._messages = messages

    def poll(self, timeout: float) -> _Message | None:
        return self._messages.pop(0) if self._messages else None

    def consume(self, num_messages: int, timeout: float) -> list[_Message]:
        batch, self._messages = self._messages[:num_messages], self._messages[num_messages:]
        return batch


def _decision(uetr: str, mode: str = "RULES_ONLY", version: int | None = None) -> dict[str, Any]:
    return {"uetr": uetr, "mode": mode, "model_version": version}


def _collect(
    messages: list[_Message],
    *,
    start_ms: int,
    expect: int,
    book: LatencyBook | None = None,
    stop_p99_ms: float | None = None,
    push_url: str | None = None,
) -> tuple[dict[str, Any], threading.Event]:
    """Runs the child's loop in this process and returns the summary it sends back."""
    parent, child = multiprocessing.Pipe()
    failed = threading.Event()
    try:
        parent.send(("start", start_ms))
        parent.send(("finish", None, expect, 0.0, 30.0))
        collect._collect(
            _Consumer(messages),
            child,
            failed,
            run_id="r",
            book=LatencyBook() if book is None else book,
            stop_p99_ms=stop_p99_ms,
            push_url=push_url,
        )
        kind, summary = parent.recv()
    finally:
        parent.close()
        child.close()
    assert kind == "summary"
    return summary, failed


def test_the_child_skips_other_runs_counts_the_dlq_and_stops_on_a_failed_step() -> None:
    now = time.time_ns() // 1_000_000
    start = now - 5_000  # step 0 (1 s) ended 4 s ago
    messages = [
        _Message(DECISIONS_TOPIC, _decision("a"), sent=start + 10),
        _Message(DECISIONS_TOPIC, _decision("b", "MODEL", 7), sent=start + 20),
        _Message(DECISIONS_TOPIC, _decision("c"), run_id="other", sent=start + 30),
        _Message(DECISIONS_TOPIC, None),
        _Message(DLQ_TOPIC, {"error_code": "PARSE_ERROR"}),
        _Message(DLQ_TOPIC, {"error_code": "PARSE_ERROR"}, run_id="other"),
    ]
    summary, failed = _collect(
        messages,
        start_ms=start,
        expect=2,
        book=LatencyBook(step_s=1.0, step_rates=[10]),  # 2 of 10 arrived: step 0 failed
        stop_p99_ms=250,
    )
    assert (summary["decisions"], summary["unique_uetrs"]) == (2, 2)
    assert summary["by_label"] == {"rules_only": 1, "7": 1}
    assert (summary["dlq_total"], summary["dlq_by_code"]) == (1, {"PARSE_ERROR": 1})
    assert summary["timed_out"] is False
    assert summary["steps"][0]["verdict"] == "failed"
    assert failed.is_set()


@pytest.mark.parametrize(("stop_p99_ms", "stops"), [(250, True), (None, False)])
def test_a_dlq_record_stops_a_step_run(stop_p99_ms: float | None, stops: bool) -> None:
    start = time.time_ns() // 1_000_000 - 500  # inside step 0 of 1 s: no step is judged yet
    messages = [
        _Message(DECISIONS_TOPIC, _decision("a"), sent=start + 10),
        _Message(DLQ_TOPIC, {"error_code": "PARSE_ERROR"}),
    ]
    summary, failed = _collect(
        messages,
        start_ms=start,
        expect=1,
        book=LatencyBook(step_s=1.0, step_rates=[10]),
        stop_p99_ms=stop_p99_ms,
    )
    assert summary["dlq_total"] == 1 and summary["steps"][0]["verdict"] == "unjudged"
    assert failed.is_set() is stops


def test_push_failure_does_not_stop_collection(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(collect, "push_to_gateway", refuse)
    now = time.time_ns() // 1_000_000
    messages = [_Message(DECISIONS_TOPIC, _decision(f"u{i}"), sent=now) for i in range(50)]
    with caplog.at_level(logging.WARNING, logger="rg_sim.collect"):
        summary, _ = _collect(messages, start_ms=now, expect=50, push_url="127.0.0.1:1")
    assert summary["decisions"] == 50
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def _finish_in_a_thread(
    messages: list[_Message],
    expect: int,
    *,
    start_ms: int,
    book: LatencyBook,
    stop_p99_ms: float | None = None,
    timeout_s: float = 10,
    cut_at_ms: int | None = None,
) -> dict[str, Any]:
    """LiveCollector.finish against the child's loop on a thread in place of the spawned child."""
    collector = LiveCollector("127.0.0.1:1", "r", push_url=None)
    parent, child = multiprocessing.Pipe()
    collector._conn = parent
    worker = threading.Thread(
        target=collect._collect,
        args=(_Consumer(messages), child, threading.Event()),
        kwargs={"run_id": "r", "book": book, "stop_p99_ms": stop_p99_ms, "push_url": None},
    )
    worker.start()
    try:
        collector.mark_start(start_ms)
        return collector.finish(expect, idle_s=0.5, timeout_s=timeout_s, cut_at_ms=cut_at_ms)
    finally:
        if worker.is_alive():  # finish raised: end the loop instead of hanging the test
            parent.send(("close",))
        worker.join()
        parent.close()
        child.close()


def _finish_through_the_parent(cut_from_now_ms: int | None) -> dict[str, Any]:
    """One 1 s step at 100/s whose 100 payments all arrive in about 5 ms. The step ends 50 ms after
    finish is called, as a full replay's last step does: its last send is 1/rate before the end.
    """
    now = time.time_ns() // 1_000_000
    messages = [_Message(DECISIONS_TOPIC, _decision(f"u{i}"), sent=now - 5) for i in range(100)]
    return _finish_in_a_thread(
        messages,
        100,
        start_ms=now - 950,
        book=LatencyBook(step_s=1.0, step_rates=[100]),
        stop_p99_ms=100,
        cut_at_ms=None if cut_from_now_ms is None else now + cut_from_now_ms,
    )


def test_a_dlq_record_ends_finish_and_is_reported_as_dlq_not_lost() -> None:
    # Two payments sent: one decided, one sent to the DLQ, which never gets a decision.
    now = time.time_ns() // 1_000_000
    messages = [
        _Message(DECISIONS_TOPIC, _decision("a"), sent=now - 5),
        _Message(DLQ_TOPIC, {"error_code": "PARSE_ERROR"}),
    ]
    summary = _finish_in_a_thread(messages, 2, start_ms=now - 10, book=LatencyBook(), timeout_s=5)
    assert summary["timed_out"] is False
    assert (summary["lost"], summary["dlq_total"]) == (0, 1)


def test_a_full_replay_judges_its_last_step_though_finish_comes_before_its_end() -> None:
    summary = _finish_through_the_parent(cut_from_now_ms=None)
    assert summary["steps"][0]["verdict"] == "passed"
    assert summary["knee_rate"] == 100


def test_a_cut_inside_a_step_makes_it_partial_and_keeps_it_out_of_the_knee() -> None:
    summary = _finish_through_the_parent(cut_from_now_ms=-400)
    assert summary["steps"][0]["received"] == 100
    assert summary["steps"][0]["verdict"] == "partial"
    assert summary["knee_rate"] is None


def test_a_cut_heard_of_late_takes_back_the_verdict_of_the_step_it_cut() -> None:
    # The collector can judge a step before the news arrives that the replay stopped inside it.
    book = LatencyBook(step_s=1.0, step_rates=[1, 1])
    book.start(0)
    for sent in (500, 1_500):
        book.add(f"u{sent}", sent, sent + 5, "ALLOW")
    assert [book.judge(k, 5_000, 100) for k in (0, 1)] == [False, False]
    book.end(1_600)
    assert [book._verdict(k) for k in (0, 1)] == ["passed", "partial"]


def test_after_the_fact_summary_has_no_latency() -> None:
    assert "latency_ms" not in summarise([], [], None)


def _vm(host_ms: int, skew_ms: int) -> int:
    return host_ms + skew_ms


@pytest.mark.parametrize("skew_ms", [20_000, -20_000])
def test_kill_evidence_puts_the_vm_clock_on_the_host_clock(skew_ms: int) -> None:
    # decided_at_wall is the VM's clock; the kill and restart are the host's (plan D1). A 20 s skew
    # must neither fail a good run nor pass one with no decision before the kill or after the
    # restart.
    kill, restart = 1_000_000, 1_010_000
    bounds = (skew_ms - 40, skew_ms + 40)  # a 40 ms docker exec bracket
    good = {"first_decided_at_wall": _vm(kill - 5_000, skew_ms)}
    good["last_decided_at_wall"] = _vm(restart + 5_000, skew_ms)
    assert decided_around(good, kill, restart, bounds) == (True, True)
    between = {"first_decided_at_wall": _vm(kill + 5_000, skew_ms)}
    between["last_decided_at_wall"] = _vm(restart - 5_000, skew_ms)
    assert decided_around(between, kill, restart, bounds) == (False, False)
    inside_error = {"first_decided_at_wall": _vm(kill - 30, skew_ms)}
    inside_error["last_decided_at_wall"] = _vm(restart + 30, skew_ms)
    assert decided_around(inside_error, kill, restart, bounds) == (False, False)
    none = {"first_decided_at_wall": None, "last_decided_at_wall": None}
    assert decided_around(none, kill, restart, bounds) == (False, False)


def test_vm_clock_skew_is_bounded_by_the_host_readings_around_docker_exec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    readings = iter([1_000, 1_040])  # host ms before and after docker exec
    asked: list[list[str]] = []

    def run(cmd: list[str], **kwargs: Any) -> Any:
        asked.append(cmd)
        return SimpleNamespace(stdout="21020\n")  # the VM's date +%s%3N

    monkeypatch.setattr(collect, "_ms", lambda: next(readings))
    monkeypatch.setattr(subprocess, "run", run)
    assert vm_clock_skew("abc") == (21_020 - 1_040 - 1, 21_020 + 1 - 1_000)
    assert asked == [["docker", "exec", "abc", "date", "+%s%3N"]]
