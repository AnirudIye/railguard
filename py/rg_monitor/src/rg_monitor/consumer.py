"""Kafka records to the Postgres logs (§11.1): COPY into temp staging tables, then one
INSERT ... ON CONFLICT DO NOTHING per log, so a redelivered batch adds nothing (R4).

Days come from sim event time only (§4.2): a decision's and shadow score's event_time, a
label's labelled_at, and a DLQ record's Kafka timestamp, which the scorer keeps from the inbound
record (R5).
"""

import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, NamedTuple

from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, text

from rg_common.inventory import ensure_partition
from rg_common.models import Decision, DlqRecord, Label, ShadowScore

log = logging.getLogger(__name__)

DAY_MS = 86_400_000
DECISIONS_TOPIC = "payments.decisions.v1"
SHADOW_TOPIC = "payments.shadow.v1"
LABELS_TOPIC = "payments.labels.v1"
DLQ_TOPIC = "payments.dlq.v1"
TOPICS = (DECISIONS_TOPIC, SHADOW_TOPIC, LABELS_TOPIC, DLQ_TOPIC)
MODELS: dict[str, type[BaseModel]] = {
    DECISIONS_TOPIC: Decision,
    SHADOW_TOPIC: ShadowScore,
    LABELS_TOPIC: Label,
    DLQ_TOPIC: DlqRecord,
}

DECISION_COLS = (
    "sim_day", "uetr", "event_time", "decision", "score", "model_name", "model_version", "mode",
    "rules_fired", "features", "amount_cents", "kafka_partition", "kafka_offset",
)  # fmt: skip
SHADOW_COLS = (
    "sim_day", "uetr", "event_time", "model_name", "model_version", "score", "would_decide",
    "champion_version", "champion_decision", "kafka_partition", "kafka_offset",
)  # fmt: skip
LABEL_COLS = ("uetr", "is_fraud", "fraud_type", "labelled_at", "label_sim_day", "source")
DLQ_COLS = ("sim_day", "error_code", "kafka_partition", "kafka_offset")
COLS = {
    "decision_log": DECISION_COLS, "shadow_log": SHADOW_COLS,
    "label_log": LABEL_COLS, "dlq_log": DLQ_COLS,
}  # fmt: skip

# Rows inserted now count as duplicates when their payment already had a row before this batch, or
# an earlier offset in it. The CTE's own inserts are invisible to the outer query.
_INSERT_DECISIONS = f"""
WITH ins AS (
    INSERT INTO decision_log ({", ".join(DECISION_COLS)})
    SELECT {", ".join(DECISION_COLS)} FROM stage_decision_log
    ON CONFLICT DO NOTHING
    RETURNING sim_day, uetr, kafka_offset
)
SELECT i.sim_day, count(*) FROM ins i
WHERE EXISTS (SELECT 1 FROM decision_log d WHERE d.sim_day = i.sim_day AND d.uetr = i.uetr)
   OR EXISTS (SELECT 1 FROM ins j WHERE j.sim_day = i.sim_day AND j.uetr = i.uetr
              AND j.kafka_offset < i.kafka_offset)
GROUP BY i.sim_day
"""


class KafkaRecord(NamedTuple):
    topic: str
    partition: int
    offset: int
    timestamp_ms: int
    value: bytes


@dataclass
class BatchStats:
    counts: Counter[str] = field(default_factory=Counter)  # parsed records per topic
    duplicates: dict[int, int] = field(default_factory=dict)  # sim_day -> new duplicate rows
    outcomes: Counter[tuple[str, str, str]] = field(default_factory=Counter)  # decision, mode, v
    # decision partition -> its latest event time in the batch; days close on the slowest one
    partition_max: dict[int, int] = field(default_factory=dict)


def sim_day(event_ms: int, run_start_ms: int) -> int:
    return (event_ms - run_start_ms) // DAY_MS + 1


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def _rows(rec: KafkaRecord, m: Any, run_start_ms: int) -> tuple[str, tuple[Any, ...]]:
    pos = (rec.partition, rec.offset)
    if isinstance(m, Decision):
        ms = _ms(m.event_time)
        return "decision_log", (
            sim_day(ms, run_start_ms), m.uetr, datetime.fromisoformat(m.event_time), m.decision,
            m.score, m.model_name, m.model_version, m.mode, m.rules_fired, m.features,
            m.amount_cents, *pos,
        )  # fmt: skip
    if isinstance(m, ShadowScore):
        return "shadow_log", (
            sim_day(_ms(m.event_time), run_start_ms), m.uetr,
            datetime.fromisoformat(m.event_time), m.model_name, m.model_version, m.score,
            m.would_decide, m.champion_version, m.champion_decision, *pos,
        )  # fmt: skip
    if isinstance(m, Label):
        return "label_log", (
            m.uetr, m.is_fraud, m.fraud_type, datetime.fromisoformat(m.labelled_at),
            sim_day(_ms(m.labelled_at), run_start_ms), m.source,
        )  # fmt: skip
    assert isinstance(m, DlqRecord)
    return "dlq_log", (sim_day(rec.timestamp_ms, run_start_ms), m.error_code, *pos)


def write_batch(conn: Connection, records: Sequence[KafkaRecord], run_start_ms: int) -> BatchStats:
    """Parse, stage and insert one batch, then commit. Returns what it saw."""
    stats = BatchStats()
    staged: dict[str, list[tuple[Any, ...]]] = {table: [] for table in COLS}
    for rec in records:
        try:
            m = MODELS[rec.topic].model_validate_json(rec.value)
        except ValidationError:
            # shortcut: a record breaking its contract is logged and skipped, never retried forever
            log.warning("skipping %s[%d]@%d: not a valid record", *rec[:3])
            continue
        table, row = _rows(rec, m, run_start_ms)
        staged[table].append(row)
        stats.counts[rec.topic] += 1
        if isinstance(m, Decision):
            stats.outcomes[(m.decision, m.mode, str(m.model_version or ""))] += 1
            ms = _ms(m.event_time)
            stats.partition_max[rec.partition] = max(ms, stats.partition_max.get(rec.partition, ms))
    if not any(staged.values()):
        return stats

    for day in sorted({row[0] for row in staged["decision_log"]}):
        ensure_partition(conn, day)
    raw = conn.connection.driver_connection
    assert raw is not None
    for table, rows in staged.items():
        if not rows:
            continue
        names = ", ".join(COLS[table])
        # SQLAlchemy runs the DDL, so its transaction is open and conn.commit() commits the COPY
        conn.execute(text(f"CREATE TEMP TABLE stage_{table} (LIKE {table}) ON COMMIT DROP"))
        with raw.cursor() as cur, cur.copy(f"COPY stage_{table} ({names}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)
        if table == "decision_log":
            stats.duplicates = {int(d): int(n) for d, n in conn.execute(text(_INSERT_DECISIONS))}
        else:
            conn.execute(
                text(
                    f"INSERT INTO {table} ({names}) SELECT {names} FROM stage_{table} "
                    "ON CONFLICT DO NOTHING"
                )
            )
    conn.commit()
    return stats
