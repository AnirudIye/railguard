"""rg-sim replay: send a run's payments to Kafka as pacs.008 XML in event-time order (spec 7.8).

Record timestamps are event times; the rg-sent-at header is wall-clock time at produce, used
only to measure latency (spec 4.2).
"""

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl
from confluent_kafka import Producer

from rg_common.models import PaymentEvent
from rg_common.pacs008 import render_pacs008, xsd_validate
from rg_sim.generate import PAYMENT_EVENT_COLUMNS

INBOUND_TOPIC = "payments.inbound.v1"
DAY_MS = 86_400_000
Message = tuple[str, bytes, int]  # key, value, record timestamp (event time, epoch ms)


@dataclass(frozen=True)
class Run:
    run_id: str
    start_ms: int
    payments: pl.DataFrame  # payment_event columns plus event_ms, in (created_at, uetr) order


def load_run(run_dir: Path) -> Run:
    manifest = json.loads((run_dir / "manifest.json").read_text())
    payments = pl.read_parquet(run_dir / "payments.parquet", columns=PAYMENT_EVENT_COLUMNS)
    payments = payments.with_columns(
        event_ms=pl.col("created_at")
        .str.to_datetime("%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="ms", time_zone="UTC")
        .dt.epoch("ms")
    )
    start_ms = int(datetime.fromisoformat(manifest["start"]).timestamp() * 1000)
    return Run(manifest["run_id"], start_ms, payments)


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


def plan_schedule(
    event_ms: npt.NDArray[np.int64], speed: float | None, rate: float | None
) -> npt.NDArray[np.float64]:
    """Seconds after replay start at which each event is sent.

    speed is simulated seconds per real second (None: as fast as possible); rate caps sends per
    second. With a cap, send i happens at max(its own time, send i-1 + 1/rate), computed
    without a Python loop as i/rate + running max of (time_j - j/rate).
    """
    n = len(event_ms)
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
        self._run_id = run_id.encode()
        self.delivered = 0
        self.failed = 0
        self.first_error: str | None = None

    def _on_delivery(self, err: Any, _msg: Any) -> None:
        if err is None:
            self.delivered += 1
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
            "produced": self.delivered,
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
) -> dict[str, Any]:
    """Produce the selected payments; XSD-check a seeded sample and stop on any failure."""
    frame = select_days(run.payments, run.start_ms, from_day, to_day)
    schedule = plan_schedule(frame["event_ms"].to_numpy(), speed, rate)
    check = np.random.default_rng(seed).random(frame.height) < validate_fraction
    sender = Sender(bootstrap, run.run_id)
    validated = 0
    started = time.monotonic()
    for i, (key, value, timestamp_ms) in enumerate(payment_messages(frame)):
        if check[i]:
            errors = xsd_validate(value)
            if errors:
                sender.close()
                raise ValueError(f"rendered payment {i} failed the XSD: {errors[:3]}")
            validated += 1
        delay = schedule[i] - (time.monotonic() - started)
        if delay > 0:
            time.sleep(delay)
        sender.send(INBOUND_TOPIC, key, value, timestamp_ms)
    return {"run_id": run.run_id, "selected": frame.height, "validated": validated} | sender.close()
