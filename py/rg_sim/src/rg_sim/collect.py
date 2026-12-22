"""What came out of the scorer for one run (spec 12.4, 13.1).

LiveCollector times each decision as it arrives: host receipt minus the rg-sent-at header, both on
the host clock (plan D1), kept exactly in integer ms (D2), with the steps of a step test judged as
D6 says and a histogram pushed to the Pushgateway (D3). rg-load collect, the after-the-fact count,
reads a run's decisions and DLQ records later for duplicates, losses and gaps, but no latency.
"""

import json
import logging
import multiprocessing
import subprocess
import sys
import threading
import time
import traceback
import uuid
from array import array
from collections import Counter
from collections.abc import Mapping, Sequence
from hashlib import blake2b
from multiprocessing.connection import Connection
from types import TracebackType
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt
from confluent_kafka import Consumer, TopicPartition
from prometheus_client import CollectorRegistry, Histogram, delete_from_gateway, push_to_gateway

DECISIONS_TOPIC = "payments.decisions.v1"
DLQ_TOPIC = "payments.dlq.v1"
Record = tuple[Mapping[str, Any], Mapping[str, str]]  # JSON value, headers

QUANTILES = {"p50": 0.5, "p90": 0.9, "p95": 0.95, "p99": 0.99, "p999": 0.999}
PUSH_JOB = "rg-load"
PUSH_EVERY_S = 5.0
# D3's 5 ms to 5 s, in seconds: the Grafana panel reads the histogram as seconds.
PUSH_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.15, 0.25, 0.5, 1.0, 2.5, 5.0)

log = logging.getLogger(__name__)


def _ms() -> int:
    return time.time_ns() // 1_000_000


def _nearest_rank(values: npt.NDArray[Any], q: float) -> float:
    # Fractions, not percentile(99.9): 99.9 / 100 rounds up and moves p999 one rank.
    return float(np.quantile(values, q, method="inverted_cdf"))


class LatencyBook:
    """Everything one run received, in arrays rather than per-record objects (about 3 million
    decisions at most), and the verdict on each step of a step test (plan D6)."""

    def __init__(self, step_s: float | None = None, step_rates: Sequence[float] = ()) -> None:
        self.step_rates = list(step_rates)
        self._step_s = step_s or 0.0
        self._start_ms: int | None = None
        self._end_ms: int | None = None
        self._latency = array("i")  # ms
        self._sent = array("q")  # rg-sent-at, host epoch ms; a payment's step comes from it
        self._uetrs = bytearray()  # 16-byte digests: 48 MB at 3 million; a set of str, ~340 MB
        self._labels: Counter[str] = Counter()
        self._verdicts: dict[int, bool] = {}  # True: failed

    @property
    def decisions(self) -> int:
        return len(self._latency)

    def start(self, wall_ms: int) -> None:
        """Schedule time 0 on the host clock."""
        self._start_ms = wall_ms

    def end(self, wall_ms: int) -> None:
        """The replay was stopped early: a step that ends after wall_ms is partial, never judged."""
        self._end_ms = wall_ms
        # This can arrive after such a step was judged.
        self._verdicts = {k: v for k, v in self._verdicts.items() if self._bounds(k)[1] <= wall_ms}

    def add(self, uetr: str, sent_ms: int, receipt_ms: int, label: str) -> None:
        self._latency.append(receipt_ms - sent_ms)
        self._sent.append(sent_ms)
        self._uetrs += blake2b(uetr.encode(), digest_size=16).digest()
        self._labels[label] += 1

    def _bounds(self, k: int) -> tuple[float, float]:
        assert self._start_ms is not None
        first = self._start_ms + k * self._step_s * 1000
        return first, first + self._step_s * 1000

    def _step(self, k: int) -> npt.NDArray[np.int32]:
        """Latencies of the decisions whose rg-sent-at falls in step k.

        Two masks, no sort: judge runs between polls, where a slow call delays receipt stamps.
        A duplicate decision counts as received; duplicate_decisions reports it.
        """
        if self._start_ms is None:
            return np.zeros(0, dtype=np.int32)
        first, end = self._bounds(k)
        sent = np.frombuffer(self._sent, dtype=np.int64)
        return np.frombuffer(self._latency, dtype=np.int32)[(sent >= first) & (sent < end)]

    def judge(self, k: int, now_ms: int, threshold_ms: float) -> bool | None:
        """None until now_ms reaches step k's end plus threshold_ms; then True if it failed.

        A payment of the step not received by then counts as slower than the threshold, so the
        step fails when more than 1% of round(rate * step_s) is missing (plan D6). Records that
        arrive later can't change it: they are slower than the threshold too.
        """
        if k in self._verdicts:
            return self._verdicts[k]
        if self._start_ms is None:
            return None
        _, end = self._bounds(k)
        cut_short = self._end_ms is not None and self._end_ms < end
        if now_ms < end + threshold_ms or cut_short:
            return None
        latency = self._step(k)
        missing = max(0, round(self.step_rates[k] * self._step_s) - latency.size)
        sample = np.concatenate([latency, np.full(missing, np.inf)])
        failed = bool(sample.size) and _nearest_rank(sample, 0.99) > threshold_ms
        self._verdicts[k] = failed
        return failed

    def _verdict(self, k: int) -> str:
        if k in self._verdicts:
            return "failed" if self._verdicts[k] else "passed"
        if self._start_ms is not None and self._end_ms is not None:
            first, end = self._bounds(k)
            if first <= self._end_ms < end:
                return "partial"
        return "unjudged"

    def _step_summary(self, k: int) -> dict[str, Any]:
        latency = self._step(k)
        return {
            "rate": self.step_rates[k],
            "expected": round(self.step_rates[k] * self._step_s),
            "received": latency.size,
            "p50": int(_nearest_rank(latency, 0.5)) if latency.size else None,
            "p99": int(_nearest_rank(latency, 0.99)) if latency.size else None,
            "verdict": self._verdict(k),
        }

    def summary(self) -> dict[str, Any]:
        latency = np.frombuffer(self._latency, dtype=np.int32)
        unique = len(np.unique(np.frombuffer(self._uetrs, dtype="V16")))
        values, counts = np.unique(latency, return_counts=True)
        steps = [self._step_summary(k) for k in range(len(self.step_rates))]
        verdicts = [step["verdict"] for step in steps]
        first_failure = verdicts.index("failed") if "failed" in verdicts else len(steps)
        passed = [s["rate"] for s in steps[:first_failure] if s["verdict"] == "passed"]
        return {
            "decisions": len(latency),
            "unique_uetrs": unique,
            "duplicate_decisions": len(latency) - unique,
            "by_label": dict(self._labels),
            "latency_ms": {"count": len(latency)}
            | {
                name: int(_nearest_rank(latency, q)) if latency.size else None
                for name, q in QUANTILES.items()
            }
            | {
                "max": int(latency.max()) if latency.size else None,
                "histogram": dict(zip(values.tolist(), counts.tolist(), strict=True)),
            },
            "steps": steps,
            "knee_rate": max(passed, default=None),
        }


class _Consumer(Protocol):
    def poll(self, timeout: float) -> Any: ...

    def consume(self, num_messages: int, timeout: float) -> list[Any]: ...


class _Flag(Protocol):
    def set(self) -> None: ...


def _push_every(url: str, run_id: str, registry: CollectorRegistry, stop: threading.Event) -> None:
    """Pushes on its own thread, so a slow Pushgateway never delays a receipt stamp."""
    warned = False
    while True:
        try:
            push_to_gateway(
                url, job=PUSH_JOB, registry=registry, grouping_key={"run_id": run_id}, timeout=5
            )
        except Exception as error:  # a failed push never stops collection (plan D3)
            if not warned:
                log.warning(
                    "can't push rg_load_e2e_latency_seconds to %s (%s); collecting on, and later"
                    " push failures are not logged",
                    url,
                    error,
                )
            warned = True
        if stop.wait(PUSH_EVERY_S):
            return


def _collect(
    consumer: _Consumer,
    conn: Connection,
    failed: _Flag,
    *,
    run_id: str,
    book: LatencyBook,
    stop_p99_ms: float | None,
    push_url: str | None,
) -> None:
    """The child's loop. Takes ("start", wall_ms), ("finish", cut_at_ms or None, expect, idle_s,
    timeout_s) and ("close",) from conn; answers finish with ("summary", dict)."""
    registry = CollectorRegistry()
    histogram = Histogram(
        "rg_load_e2e_latency_seconds",
        "Host receipt of the decision minus rg-sent-at (synthetic data)",
        buckets=PUSH_BUCKETS,
        registry=registry,
    )
    stop_pushing = threading.Event()
    pusher = None
    if push_url:
        pusher = threading.Thread(
            target=_push_every, args=(push_url, run_id, registry, stop_pushing), daemon=True
        )
        pusher.start()
    dlq: Counter[str] = Counter()
    judged = 0
    finish: tuple[int, float, float] | None = None  # expect, idle_s, monotonic deadline
    last_record = time.monotonic()
    try:
        while True:
            while conn.poll():
                command, *args = conn.recv()
                if command == "start":
                    book.start(args[0])
                elif command == "finish":
                    if args[0] is not None:
                        book.end(args[0])
                    finish = (args[1], args[2], time.monotonic() + args[3])
                else:
                    return
            # poll waits for the first record; consume(timeout=0) takes what is already fetched
            # without waiting to fill a batch, so the stamp is taken as the batch returns.
            first = consumer.poll(0.1)  # not `if first`: a Message's len() is its value's
            batch = [] if first is None else [first, *consumer.consume(10_000, 0)]
            receipt_ms = _ms()
            for message in batch:
                if message.error():
                    continue
                headers = _headers(message.headers())
                raw = message.value()
                if headers.get("rg-run-id") != run_id or raw is None:
                    continue
                last_record = time.monotonic()
                value = json.loads(raw)
                if message.topic() == DLQ_TOPIC:
                    dlq[value["error_code"]] += 1
                    if stop_p99_ms is not None:  # a step test stops at any DLQ record (plan D5)
                        failed.set()
                    continue
                sent_ms = int(headers["rg-sent-at"])
                label = str(value["model_version"]) if value["mode"] == "MODEL" else "rules_only"
                book.add(value["uetr"], sent_ms, receipt_ms, label)
                histogram.observe((receipt_ms - sent_ms) / 1000)
            if stop_p99_ms is not None:
                now_ms = _ms()
                while judged < len(book.step_rates):
                    verdict = book.judge(judged, now_ms, stop_p99_ms)
                    if verdict is None:
                        break
                    if verdict:
                        failed.set()
                    judged += 1
            if finish is not None:
                expect, idle_s, deadline = finish
                idle = time.monotonic() - last_record >= idle_s
                timed_out = time.monotonic() >= deadline
                # A DLQ'd payment never gets a decision: it is in expect, reported as DLQ.
                if (book.decisions + dlq.total() >= expect and idle) or timed_out:
                    extra = {"dlq_total": dlq.total(), "dlq_by_code": dict(dlq)}
                    conn.send(("summary", book.summary() | extra | {"timed_out": timed_out}))
                    return
    finally:
        stop_pushing.set()
        if pusher is not None:
            pusher.join()


def _end_offsets(consumer: Consumer) -> list[TopicPartition]:
    """Every partition of both topics at its current high watermark: the run's records all
    come after it, so none can be missed."""
    topics = consumer.list_topics(timeout=30).topics
    partitions = []
    for topic in (DECISIONS_TOPIC, DLQ_TOPIC):
        if topic not in topics or topics[topic].error is not None or not topics[topic].partitions:
            raise RuntimeError(f"topic {topic} has no partitions")
        for p in topics[topic].partitions:
            _, high = consumer.get_watermark_offsets(TopicPartition(topic, p), timeout=30)
            partitions.append(TopicPartition(topic, p, high))
    return partitions


def _child(
    bootstrap: str,
    run_id: str,
    step_s: float | None,
    step_rates: list[float],
    stop_p99_ms: float | None,
    push_url: str | None,
    conn: Connection,
    failed: _Flag,
) -> None:
    """The spawned process: assigns both topics at their end, says ready, then collects."""
    consumer = None
    try:
        consumer = Consumer(
            {
                "bootstrap.servers": bootstrap,
                "group.id": f"rg-live-{uuid.uuid4()}",
                "isolation.level": "read_committed",
                "enable.auto.commit": False,
            }
        )
        consumer.assign(_end_offsets(consumer))
        conn.send(("ready",))
        book = LatencyBook(step_s, step_rates)
        _collect(
            consumer,
            conn,
            failed,
            run_id=run_id,
            book=book,
            stop_p99_ms=stop_p99_ms,
            push_url=push_url,
        )
    except Exception:  # the parent raises it
        conn.send(("error", traceback.format_exc()))
    finally:
        if consumer is not None:
            consumer.close()


class LiveCollector:
    """Times one run's decisions in a spawned child process (plan D1-D3, D6).

    The parent talks to the child over a pipe and reads its stop flag; replay calls mark_start
    and should_stop, so both stay cheap: a pipe write and a flag read.
    """

    def __init__(
        self,
        bootstrap: str,
        run_id: str,
        *,
        step_s: float | None = None,
        step_rates: Sequence[float] = (),
        stop_p99_ms: float | None = None,
        push_url: str | None = "127.0.0.1:9091",
    ) -> None:
        self._run_id = run_id
        self._push_url = push_url
        context = multiprocessing.get_context("spawn")
        self._conn, child_conn = context.Pipe()
        self._failed = context.Event()
        self._process = context.Process(
            target=_child,
            args=(
                bootstrap,
                run_id,
                step_s,
                list(step_rates),
                stop_p99_ms,
                push_url,
                child_conn,
                self._failed,
            ),
            daemon=True,
        )
        self._child_conn = child_conn

    def _receive(self, timeout_s: float, waiting_for: str) -> list[Any]:
        if not self._conn.poll(timeout_s):
            raise TimeoutError(f"the collector gave no {waiting_for} within {timeout_s:.0f} s")
        kind, *rest = self._conn.recv()
        if kind == "error":
            raise RuntimeError(f"the collector failed:\n{rest[0]}")
        return list(rest)

    def __enter__(self) -> "LiveCollector":
        # `python -` names its main "<stdin>", which the spawned child would try to run as a file;
        # the child needs only this module.
        main = sys.modules["__main__"].__dict__
        stdin = main.pop("__file__") if main.get("__file__") == "<stdin>" else None
        try:
            self._process.start()
        finally:
            if stdin is not None:
                main["__file__"] = stdin
        self._child_conn.close()  # the child's end lives in the child: its exit then reads as EOF
        try:
            self._receive(60, "ready (both topics assigned at their end)")
        except BaseException:
            self._stop()
            raise
        return self

    def mark_start(self, wall_ms: int) -> None:
        self._conn.send(("start", wall_ms))

    def should_stop(self) -> bool:
        """True once a step failed or, in a step test, a DLQ record arrived."""
        return self._failed.is_set()

    def finish(
        self, expect: int, idle_s: float, timeout_s: float, *, cut_at_ms: int | None = None
    ) -> dict[str, Any]:
        """Collects until expect decisions and DLQ records are in and none came for idle_s, or
        for timeout_s. Lost counts the payments that got neither.

        cut_at_ms is the host wall ms at which the replay was stopped early (stopped_by "signal",
        "driver" or "errors"): a step that ends after it is partial. Leave it None when the replay
        sent its whole schedule ("end" or "duration"), so every step is judged in full; its last
        send comes 1/rate before the step's end, which finish's own clock can't tell apart.
        """
        self._conn.send(("finish", cut_at_ms, expect, idle_s, timeout_s))
        (summary,) = self._receive(timeout_s + 60, "summary")
        return dict(summary) | {"lost": expect - summary["unique_uetrs"] - summary["dlq_total"]}

    def _stop(self) -> None:
        try:
            self._conn.send(("close",))
        except OSError:  # the child has already gone
            pass
        self._process.join(10)
        if self._process.is_alive():
            self._process.terminate()
            self._process.join()
        self._conn.close()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            self._stop()
        finally:
            if self._push_url:
                try:
                    delete_from_gateway(
                        self._push_url,
                        job=PUSH_JOB,
                        grouping_key={"run_id": self._run_id},
                        timeout=5,
                    )
                except Exception as error:
                    log.warning("can't delete Pushgateway group %s (%s)", self._run_id, error)


def _gaps(decisions: Sequence[Record]) -> dict[str, Any]:
    """Version mix and holes in the decision stream, in decided_at_wall order (roadmap G10).
    version_switches can exceed the swaps: for a moment, partitions still on the old version
    interleave with those on the new one."""
    rows = sorted(
        (
            (v["decided_at_wall"], v["mode"] == "MODEL", v.get("model_version"))
            for v, _ in decisions
        ),
        key=lambda r: r[0],
    )
    labels = [str(ver or "no_version") if is_model else "rules_only" for _, is_model, ver in rows]
    model_times = [at for at, is_model, _ in rows if is_model]
    first, last = (model_times[0], model_times[-1]) if model_times else (0, -1)
    times = [at for at, _, _ in rows]
    return {
        "by_model_version": dict(Counter(labels)),
        "rules_only_between_models": sum(
            1 for at, is_model, _ in rows if not is_model and first < at < last
        ),
        "max_gap_ms": max((b - a for a, b in zip(times, times[1:], strict=False)), default=None),
        "version_switches": sum(a != b for a, b in zip(labels, labels[1:], strict=False)),
        "first_decided_at_wall": times[0] if times else None,
        "last_decided_at_wall": times[-1] if times else None,
    }


def vm_clock_skew(container: str) -> tuple[int, int]:
    """Bounds, in ms, on the container's clock (the Colima VM's) minus the host's: the VM's time
    is read with docker exec between two host readings."""
    before = _ms()
    vm = subprocess.run(
        ["docker", "exec", container, "date", "+%s%3N"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    after = _ms()
    return int(vm) - after - 1, int(vm) + 1 - before  # both readings are whole ms


def decided_around(
    gaps: Mapping[str, Any], kill_ms: int, restart_ms: int, skew_ms: tuple[int, int]
) -> tuple[bool, bool]:
    """Whether decisions exist from before kill_ms and from after restart_ms, both host ms.

    decided_at_wall is on the VM's clock (plan D1), so it is moved to the host's with skew_ms, the
    bounds vm_clock_skew gives, and each answer must hold at both bounds.
    """
    first, last = gaps["first_decided_at_wall"], gaps["last_decided_at_wall"]
    low, high = skew_ms
    before = first is not None and first - low < kill_ms
    after = last is not None and last - high > restart_ms
    return before, after


def summarise(
    decisions: Sequence[Record], dlq: Sequence[Record], expect_unique: int | None
) -> dict[str, Any]:
    """Counts only: decided_at_wall is on the VM's clock and rg-sent-at on the host's (plan D1)."""
    unique = len({value["uetr"] for value, _ in decisions})
    return {
        "decisions_total": len(decisions),
        "unique_uetrs": unique,
        "duplicate_decisions": len(decisions) - unique,
        "expected_unique": expect_unique,
        "lost": None if expect_unique is None else expect_unique - unique,
        "decisions_by_outcome": dict(Counter(value["decision"] for value, _ in decisions)),
        "dlq_total": len(dlq),
        "dlq_by_code": dict(Counter(value["error_code"] for value, _ in dlq)),
        "gaps": _gaps(decisions),
    }


def _headers(raw: Any) -> dict[str, str]:
    pairs = raw.items() if isinstance(raw, dict) else (raw or [])
    return {k: v.decode() if isinstance(v, bytes) else v for k, v in pairs if v is not None}


def collect(
    bootstrap: str,
    run_id: str,
    expect_unique: int | None,
    idle_s: float,
    timeout_s: float,
    window_ms: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """Read decisions and DLQ records for run_id from the start of both topics; with window_ms,
    only records whose Kafka timestamp (event time, kept from the inbound payment) is in
    [start, end).

    Stops once expect_unique distinct UETRs have been seen (or none were expected) and no
    record of this run has arrived for idle_s seconds, or when timeout_s runs out.
    """
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": f"rg-collect-{uuid.uuid4()}",
            "auto.offset.reset": "earliest",
            "isolation.level": "read_committed",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([DECISIONS_TOPIC, DLQ_TOPIC])
    decisions: list[Record] = []
    dlq: list[Record] = []
    seen: set[str] = set()
    deadline = time.monotonic() + timeout_s
    last_record = time.monotonic()
    try:
        while time.monotonic() < deadline:
            message = consumer.poll(0.5)
            if message is None or message.error():
                enough = expect_unique is None or len(seen) >= expect_unique
                if enough and time.monotonic() - last_record >= idle_s:
                    break
                continue
            headers = _headers(message.headers())
            raw = message.value()
            if headers.get("rg-run-id") != run_id or raw is None:
                continue
            if window_ms and not window_ms[0] <= message.timestamp()[1] < window_ms[1]:
                continue
            last_record = time.monotonic()
            value = json.loads(raw)
            if message.topic() == DECISIONS_TOPIC:
                decisions.append((value, headers))
                seen.add(value["uetr"])
            else:
                dlq.append((value, headers))
    finally:
        consumer.close()
    return summarise(decisions, dlq, expect_unique) | {"timed_out": time.monotonic() >= deadline}
