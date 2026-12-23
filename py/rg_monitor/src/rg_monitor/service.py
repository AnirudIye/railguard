"""rg-monitor serve: one consumer from the four payment topics into the Postgres logs (§11.1).

Offsets are committed only after write_batch commits: a crash in between redelivers the batch,
which adds nothing (R4). A database error ends the process (compose restarts it) rather than
skipping the batch. Every 15 s it refreshes the drift gauges from monitoring_runs (P1), the lag,
and calls the close hook (close_day by default) for closed live days that have no run yet
(T5a, T6b).
"""

import logging
import math
import time
from collections.abc import Callable

from confluent_kafka import Consumer, KafkaException
from prometheus_client import Counter, Gauge, start_http_server
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from rg_common.inventory import make_engine
from rg_monitor.consumer import (
    DECISIONS_TOPIC,
    LABELS_TOPIC,
    TOPICS,
    BatchStats,
    KafkaRecord,
    sim_day,
    write_batch,
)
from rg_monitor.daily import close_day
from rg_monitor.settings import MonitorSettings

log = logging.getLogger(__name__)

GROUP = "railguard-monitor"
GRACE_MS = 10 * 60_000  # §4.2: a day closes 10 sim-minutes after the latest event passes it
BATCH_MAX = 5_000
BATCH_WAIT_S = 0.5
REFRESH_S = 15.0
SCHEMA_WAIT_S = 5.0
CLOSE_WARN_S = 60.0  # T6b: a day's close runs on the poll thread

DECISIONS = Counter(
    "railguard_monitor_decisions",
    "Decisions logged, by outcome, mode and model version.",
    ["outcome", "mode", "model_version"],
)
LABELS = Counter("railguard_monitor_labels", "Fraud labels logged.")
LAG = Gauge(
    "railguard_monitor_lag_records",
    "Offsets on the monitor's topics it hasn't read yet; NaN when unknown.",
)
LATEST_CLOSED = Gauge(
    "railguard_monitor_latest_closed_day", "Latest sim day with a monitoring run."
)
DRIFT = Gauge(
    "railguard_monitor_drift",
    "Drift, hold rate, early and test recall of each version's latest monitoring run.",
    ["model_version", "mode", "metric", "feature"],
)

CloseHook = Callable[[int], None]


def today(max_event_ms: int, run_start_ms: int) -> int:
    """§4.2: the sim day of the latest event time seen less the grace."""
    return sim_day(max_event_ms - GRACE_MS, run_start_ms)


def closed_through(partition_max: dict[int, int], assigned: set[int]) -> int | None:
    """The event time every assigned decision partition has reached: the slowest one's latest.

    None while any assigned partition has no decision yet, so nothing closes early.
    """
    if not assigned or not assigned <= partition_max.keys():
        return None
    return min(partition_max[p] for p in assigned)


def seed_partition_max(conn: Connection) -> dict[int, int]:
    """Each decision partition's latest event time already logged, for a restart (T5 fix 2)."""
    # shortcut: scans every decision_log partition once at startup; index it if startup slows
    rows = conn.execute(
        text(
            "SELECT kafka_partition, (extract(epoch FROM max(event_time)) * 1000)::bigint "
            "FROM decision_log GROUP BY kafka_partition"
        )
    ).all()
    conn.commit()
    return {int(p): int(ms) for p, ms in rows}


def days_to_close(today: int, *, live_start_day: int, done: set[int]) -> list[int]:
    """Live days before today (so closed) that have no monitoring run yet."""
    return [d for d in range(live_start_day, today) if d not in done]


def close_with(engine: Engine, *, live_start_day: int) -> CloseHook:
    """serve's close hook: close_day in its own session per day, committed (T6b)."""

    def close(day: int) -> None:
        started = time.monotonic()
        with Session(engine) as session:
            runs = close_day(session, day, live_start_day=live_start_day)
            session.commit()
        took = time.monotonic() - started
        log.info("closed sim day %d: %d monitoring runs in %.1f s", day, len(runs), took)
        if took > CLOSE_WARN_S:
            log.warning("closing sim day %d took %.0f s on the poll thread", day, took)

    return close


def wait_for_schema(engine: Engine) -> None:
    """P2: like registry-api's publisher, retry until migration 0003's tables exist."""
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM decision_log, monitoring_runs LIMIT 0"))
            return
        except SQLAlchemyError as e:
            log.warning("waiting for the monitoring tables (migration 0003): %s", e.args[0][:200])
            time.sleep(SCHEMA_WAIT_S)


def refresh_gauges(engine: Engine) -> set[int]:
    """Drift gauges from the latest run per version and mode; returns the days with a run."""
    with engine.connect() as conn:
        latest = conn.execute(
            text(
                "SELECT DISTINCT ON (r.version_id, r.mode) v.version, r.mode, r.metrics, v.meta "
                "FROM monitoring_runs r JOIN model_versions v ON v.id = r.version_id "
                "ORDER BY r.version_id, r.mode, r.sim_day DESC"
            )
        ).all()
        days = set(conn.execute(text("SELECT DISTINCT sim_day FROM monitoring_runs")).scalars())
    if not latest:
        return days
    DRIFT.clear()
    for version, mode, metrics, meta in latest:
        if metrics.get("score_psi") is not None:
            DRIFT.labels(str(version), mode, "score_psi", "").set(metrics["score_psi"])
        for feature, value in (metrics.get("csi") or {}).items():
            DRIFT.labels(str(version), mode, "csi", feature).set(value)
        for metric in ("hold_rate", "early_recall", "early_recall_labels"):
            if metrics.get(metric) is not None:  # NA stays absent, never 0
                DRIFT.labels(str(version), mode, metric, "").set(metrics[metric])
        test_recall = (meta.get("monitoring_reference") or {}).get("test_recall_at_t_hold")
        if test_recall is not None:
            DRIFT.labels(str(version), mode, "test_recall", "").set(test_recall)
    LATEST_CLOSED.set(max(days))
    return days


def _lag(consumer: Consumer) -> float:
    assigned = consumer.assignment()
    if not assigned:
        return math.nan  # not joined yet, or Kafka gone for longer than the session timeout
    total = 0
    # position() is unknown after a restart until the next record comes. The committed offset stays
    # behind at a topic's end that has no record to commit, such as an aborted transaction.
    committed = consumer.committed(assigned, timeout=5)
    for tp, read in zip(committed, consumer.position(assigned), strict=True):
        low, high = consumer.get_watermark_offsets(tp, timeout=5)
        # low: retention passed the other two; 0: Kafka was emptied, and they're from before
        total += max(0, high - max(tp.offset, read.offset, low))
    return total


def _count(stats: BatchStats) -> None:
    for (outcome, mode, version), n in stats.outcomes.items():
        DECISIONS.labels(outcome, mode, version).inc(n)
    LABELS.inc(stats.counts[LABELS_TOPIC])
    if stats.duplicates:
        log.warning("duplicate decisions by sim day: %s", stats.duplicates)


def close_days(days: list[int], close_hook: CloseHook, closed: set[int]) -> None:
    """Close days in order. A failed day stops the rest: closing a later day first would hide
    the earlier day from the hold-rate rule and move findings' first day forward."""
    for day in days:
        try:
            close_hook(day)
        except Exception:  # retried at the next refresh; the logs keep flowing
            log.exception("closing sim day %d failed", day)
            return
        closed.add(day)


def serve(settings: MonitorSettings, close_hook: CloseHook | None = None) -> None:
    LAG.set(math.nan)  # unknown until the first refresh; a new gauge says 0
    start_http_server(settings.rg_monitor_port)  # answers every path, /healthz included
    engine = make_engine(settings.database_url)
    wait_for_schema(engine)
    close_hook = close_hook or close_with(engine, live_start_day=settings.rg_live_start_day)
    consumer = Consumer(
        {
            "bootstrap.servers": settings.rg_kafka_bootstrap,
            "group.id": GROUP,
            "auto.offset.reset": "earliest",
            "isolation.level": "read_committed",
            "enable.auto.commit": False,
            # The lag's 16 requests each wait for the open fetch, and the loop waits for them: 8 s
            # in all on quiet topics with the default of 500 ms.
            "fetch.wait.max.ms": 50,
        }
    )
    consumer.subscribe(list(TOPICS))
    run_start_ms = settings.run_start_ms
    with engine.connect() as conn:
        partition_max = seed_partition_max(conn)
    closed: set[int] = set()  # days handed to the hook by this process
    next_refresh = 0.0
    log.info("consuming %s as group %s", ", ".join(TOPICS), GROUP)
    try:
        with engine.connect() as conn:
            while True:
                records = []
                for m in consumer.consume(BATCH_MAX, BATCH_WAIT_S):
                    topic, part, offset, value = m.topic(), m.partition(), m.offset(), m.value()
                    if m.error() is not None or None in (topic, part, offset, value):
                        log.warning("kafka: %s", m.error())
                        continue
                    records.append(KafkaRecord(topic, part, offset, m.timestamp()[1], value))  # type: ignore[arg-type]
                if records:
                    stats = write_batch(conn, records, run_start_ms)
                    consumer.commit(asynchronous=False)
                    _count(stats)
                    for p, ms in stats.partition_max.items():
                        partition_max[p] = max(ms, partition_max.get(p, ms))
                if time.monotonic() < next_refresh:
                    continue
                next_refresh = time.monotonic() + REFRESH_S
                try:
                    LAG.set(_lag(consumer))
                except KafkaException:
                    LAG.set(math.nan)  # so the panel says unknown, not the last number
                    log.exception("lag unknown; retrying in %.0f s", REFRESH_S)
                try:
                    done = refresh_gauges(engine)
                except SQLAlchemyError:
                    log.exception("gauge refresh failed; retrying in %.0f s", REFRESH_S)
                    continue
                through = closed_through(
                    partition_max,
                    {tp.partition for tp in consumer.assignment() if tp.topic == DECISIONS_TOPIC},
                )
                if not settings.rg_monitor_auto_close or through is None:
                    continue
                close_days(
                    days_to_close(
                        today(through, run_start_ms),
                        live_start_day=settings.rg_live_start_day,
                        done=done | closed,
                    ),
                    close_hook,
                    closed,
                )
    finally:
        consumer.close()
