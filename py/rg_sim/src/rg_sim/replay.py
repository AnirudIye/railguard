"""rg-sim replay: send a run's payments to Kafka as pacs.008 XML in event-time order (spec 7.8).

Record timestamps are event times; the rg-sent-at header is wall-clock time at produce, used
only to measure latency (spec 4.2).
"""

import json
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl
from confluent_kafka import Producer

from rg_common.models import Label, PaymentEvent
from rg_common.pacs008 import render_pacs008, xsd_validate
from rg_sim.generate import PAYMENT_EVENT_COLUMNS
from rg_sim.labels import LABEL_COLUMNS, LABEL_SCHEMA

INBOUND_TOPIC = "payments.inbound.v1"
LABELS_TOPIC = "payments.labels.v1"
DAY_MS = 86_400_000
Message = tuple[str, bytes, int]  # key, value, record timestamp (event time, epoch ms)


@dataclass(frozen=True)
class Run:
    run_id: str
    start_ms: int
    payments: pl.DataFrame  # payment_event columns plus event_ms, in (created_at, uetr) order
    labels: pl.DataFrame  # label.v1 columns plus event_ms (labelled time), in time order


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _read_days(
    path: Path,
    columns: list[str],
    time_column: str,
    start_ms: int,
    from_day: int | None,
    to_day: int | None,
) -> pl.DataFrame:
    """Lazy scan of the selected days; the timestamps are fixed-width ISO, so strings order."""
    frame = pl.scan_parquet(path)
    if from_day is not None:
        frame = frame.filter(pl.col(time_column) >= _iso(start_ms + (from_day - 1) * DAY_MS))
    if to_day is not None:
        frame = frame.filter(pl.col(time_column) < _iso(start_ms + to_day * DAY_MS))
    return frame.select(columns).collect()


def load_run(run_dir: Path, from_day: int | None = None, to_day: int | None = None) -> Run:
    """Load a run; with from_day/to_day (1-based, inclusive) only those days are read."""
    manifest = json.loads((run_dir / "manifest.json").read_text())
    start_ms = int(datetime.fromisoformat(manifest["start"]).timestamp() * 1000)
    payments = _read_days(
        run_dir / "payments.parquet",
        PAYMENT_EVENT_COLUMNS,
        "created_at",
        start_ms,
        from_day,
        to_day,
    ).with_columns(event_ms=_epoch_ms("created_at"))
    label_file = run_dir / "labels.parquet"
    labels = (
        _read_days(label_file, LABEL_COLUMNS, "labelled_at", start_ms, from_day, to_day)
        if label_file.exists()
        else pl.DataFrame(schema=LABEL_SCHEMA)
    ).with_columns(event_ms=_epoch_ms("labelled_at"))
    return Run(manifest["run_id"], start_ms, payments, labels)


def day_counts(run_dir: Path) -> dict[int, int]:
    """Payments per sim-day (day 1 is the first); reads only created_at."""
    manifest = json.loads((run_dir / "manifest.json").read_text())
    start_ms = int(datetime.fromisoformat(manifest["start"]).timestamp() * 1000)
    counts = (
        pl.scan_parquet(run_dir / "payments.parquet")
        .select(day=(_epoch_ms("created_at") - start_ms) // DAY_MS + 1)
        .group_by("day")
        .len()
        .collect()
    )
    return dict(zip(counts["day"].to_list(), counts["len"].to_list(), strict=True))


def _epoch_ms(column: str) -> pl.Expr:
    return (
        pl.col(column)
        .str.to_datetime("%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="ms", time_zone="UTC")
        .dt.epoch("ms")
    )


def select_days(
    payments: pl.DataFrame, start_ms: int, from_day: int | None, to_day: int | None
) -> pl.DataFrame:
    """Payments on sim days from_day..to_day inclusive; day 1 is the world's first day."""
    day = (pl.col("event_ms") - start_ms) // DAY_MS + 1
    keep = pl.lit(True)
    if from_day is not None:
        keep &= day >= from_day
    if to_day is not None:
        keep &= day <= to_day
    return payments.filter(keep)


def payment_messages(frame: pl.DataFrame) -> Iterator[Message]:
    for row in frame.iter_rows(named=True):
        event = PaymentEvent.model_validate(
            {column: row[column] for column in PAYMENT_EVENT_COLUMNS}
        )
        yield event.debtor_account, render_pacs008(event), row["event_ms"]


def label_message(row: dict[str, Any]) -> Message:
    label = Label.model_validate({column: row[column] for column in LABEL_COLUMNS})
    return label.uetr, label.model_dump_json().encode(), row["event_ms"]


def event_stream(run: Run, from_day: int | None, to_day: int | None) -> pl.DataFrame:
    """Payments and labels on the selected days, merged by (event time, UETR) (spec 7.8)."""
    parts = [
        select_days(frame, run.start_ms, from_day, to_day).select(
            kind=pl.lit(kind), time_ms=pl.col("event_ms"), uetr=pl.col("uetr")
        )
        for kind, frame in (("payment", run.payments), ("label", run.labels))
    ]
    return pl.concat(parts).sort("time_ms", "uetr", "kind")


def plan_schedule(
    event_ms: npt.NDArray[np.int64],
    speed: float | None,
    rate: float | None,
    *,
    rate_step: float | None = None,
    step_s: float | None = None,
    max_rate: float | None = None,
) -> npt.NDArray[np.float64]:
    """Seconds after replay start at which each event is sent.

    speed is simulated seconds per real second (None: as fast as possible); rate caps sends per
    second. With a cap, send i happens at max(its own time, send i-1 + 1/rate), computed
    without a Python loop as i/rate + running max of (time_j - j/rate). With rate_step, step k
    covers [k*step_s, (k+1)*step_s) at min(rate + k*rate_step, max_rate); needs speed=None.
    """
    n = len(event_ms)
    if rate_step is not None:
        if speed is not None or rate is None or not step_s:
            raise ValueError("a stepped schedule needs speed=None, a start rate and step_s")
        steps = int(np.ceil(n / (rate * step_s))) + 1  # the slowest step alone covers n
        rates = rate + np.arange(steps) * rate_step
        if max_rate is not None:
            rates = np.minimum(rates, max_rate)
        first = np.concatenate(
            ([0.0], np.cumsum(rates * step_s))
        )  # index of each step's first send
        i = np.arange(n)
        k = np.searchsorted(first, i, side="right") - 1
        return (k * step_s + (i - first[k]) / rates[k]).astype(np.float64)
    if speed is None or n == 0:
        base = np.zeros(n)
    else:
        base = (event_ms - event_ms[0]) / 1000.0 / speed
    if rate is None:
        return base.astype(np.float64)
    step = np.arange(n) / rate
    return (step + np.maximum.accumulate(base - step)).astype(np.float64)


class Sender:
    """Idempotent, acks=all producer that stamps the latency and run headers (spec 6.1)."""

    def __init__(self, bootstrap: str, run_id: str) -> None:
        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap,
                "enable.idempotence": True,
                "acks": "all",
                "compression.type": "zstd",
                "linger.ms": 5,
            }
        )
        # Connects now: a cold idempotent producer took half a second to get its first payment
        # acknowledged, which a load run would count as the scorer's latency (ADR-013).
        self._producer.list_topics(INBOUND_TOPIC, timeout=30)
        self._run_id = run_id.encode()
        self.delivered: Counter[str] = Counter()
        self.failed = 0
        self.first_error: str | None = None

    def _on_delivery(self, err: Any, msg: Any) -> None:
        if err is None:
            self.delivered[msg.topic()] += 1
            return
        self.failed += 1
        self.first_error = self.first_error or str(err)

    def send(self, topic: str, key: str, value: bytes, timestamp_ms: int) -> None:
        headers: list[tuple[str, str | bytes | None]] = [
            ("rg-sent-at", str(time.time_ns() // 1_000_000).encode()),
            ("rg-run-id", self._run_id),
        ]
        while True:
            try:
                self._producer.produce(
                    topic,
                    key=key.encode(),
                    value=value,
                    timestamp=timestamp_ms,
                    headers=headers,
                    on_delivery=self._on_delivery,
                )
                break
            except BufferError:  # local queue full: let deliveries drain, then retry
                self._producer.poll(0.1)
        self._producer.poll(0)

    def close(self) -> dict[str, Any]:
        unflushed = self._producer.flush(60)
        return {
            "produced": sum(self.delivered.values()),
            "produced_by_topic": dict(self.delivered),
            "errors": self.failed + unflushed,
            "first_error": self.first_error,
        }


def replay(
    run: Run,
    bootstrap: str,
    *,
    speed: float | None,
    rate: float | None,
    from_day: int | None = None,
    to_day: int | None = None,
    validate_fraction: float = 0.01,
    seed: int = 0,
    duration_s: float | None = None,
    run_id: str | None = None,
    rate_step: float | None = None,
    step_s: float | None = None,
    max_rate: float | None = None,
    max_behind_s: float | None = None,
    stop: Callable[[], bool] | None = None,
    on_start: Callable[[int], None] | None = None,
    labels: bool = True,
    stop_on_error: bool = False,
) -> dict[str, Any]:
    """Produce the selected payments and labels in event-time order; XSD-check a seeded sample
    of the payments and stop on any failure. --rate paces payments and labels together.

    Payments scheduled at or after duration_s are not sent. The replay also ends when stop()
    (checked every 256 sends) is true, when the sender falls max_behind_s behind its schedule, or,
    with stop_on_error, when a delivery has failed (checked with stop).
    """
    run_id = run_id or run.run_id
    stream = event_stream(run, from_day, to_day)
    if not labels:
        stream = stream.filter(pl.col("kind") == "payment")
    payments = payment_messages(select_days(run.payments, run.start_ms, from_day, to_day))
    label_rows = (
        label_message(row)
        for row in select_days(run.labels, run.start_ms, from_day, to_day).iter_rows(named=True)
    )
    schedule = plan_schedule(
        stream["time_ms"].to_numpy(),
        speed,
        rate,
        rate_step=rate_step,
        step_s=step_s,
        max_rate=max_rate,
    )
    total = stream.height
    if duration_s is not None:
        total = int(np.searchsorted(schedule, duration_s, side="left"))
    stopped_by = "duration" if total < stream.height else "end"
    check = np.random.default_rng(seed).random(stream.height) < validate_fraction
    times = stream["time_ms"].to_list()
    kinds = stream["kind"].to_list()
    sender = Sender(bootstrap, run_id)
    validated = 0
    worst_lag = 0.0
    first_send = last_send = 0.0
    last_payment_ms: int | None = None
    started = time.monotonic()
    started_wall_ms = time.time_ns() // 1_000_000
    if on_start is not None:
        on_start(started_wall_ms)
    for i in range(total):
        if i % 256 == 0:
            if stop is not None and stop():
                stopped_by = "signal"
                break
            if stop_on_error and sender.failed:
                stopped_by = "errors"
                break
        kind = kinds[i]
        topic = INBOUND_TOPIC if kind == "payment" else LABELS_TOPIC
        key, value, timestamp_ms = next(payments) if kind == "payment" else next(label_rows)
        if kind == "payment" and check[i]:
            errors = xsd_validate(value)
            if errors:
                sender.close()
                raise ValueError(f"rendered payment {i} failed the XSD: {errors[:3]}")
            validated += 1
        delay = schedule[i] - (time.monotonic() - started)
        if delay > 0:
            time.sleep(delay)
        now = time.monotonic()
        lag = (now - started) - schedule[i]
        worst_lag = max(worst_lag, lag)
        if max_behind_s is not None and lag > max_behind_s:
            stopped_by = "driver"
            break
        if i == 0:
            first_send = now
        sender.send(topic, key, value, timestamp_ms)
        last_send = time.monotonic()
        if kind == "payment":
            last_payment_ms = times[i]
    sent = sender.close()
    produced = sent["produced_by_topic"].get(INBOUND_TOPIC, 0)
    elapsed = last_send - first_send
    return {
        "run_id": run_id,
        "selected": kinds.count("payment"),
        "validated": validated,
        "produced": produced,
        "labels_produced": sent["produced_by_topic"].get(LABELS_TOPIC, 0),
        "errors": sent["errors"],
        "first_error": sent["first_error"],
        "started_wall_ms": started_wall_ms,
        "elapsed_s": elapsed,
        "achieved_rate": (produced - 1) / elapsed if elapsed > 0 and produced > 1 else 0.0,
        "max_behind_s": worst_lag,
        "last_day": None
        if last_payment_ms is None
        else (last_payment_ms - run.start_ms) // DAY_MS + 1,
        "stopped_by": stopped_by,
    }
