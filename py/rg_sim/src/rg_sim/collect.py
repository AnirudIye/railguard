"""rg-load collect: count what came out of the scorer for one run (spec 12.4, 13.1).

Counts decisions per UETR (duplicates, losses), DLQ records by code, and end-to-end latency
from the rg-sent-at header to decided_at_wall. M7 adds the HDR histogram and load profiles.
"""

import json
import time
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from confluent_kafka import Consumer

DECISIONS_TOPIC = "payments.decisions.v1"
DLQ_TOPIC = "payments.dlq.v1"
Record = tuple[Mapping[str, Any], Mapping[str, str]]  # JSON value, headers


def _gaps(decisions: Sequence[Record]) -> dict[str, Any]:
    """Version mix and holes in the decision stream, in decided_at_wall order (roadmap G10)."""
    rows = sorted(
        (
            (v["decided_at_wall"], v["mode"] == "MODEL", v.get("model_version"))
            for v, _ in decisions
        ),
        key=lambda r: r[0],
    )
    labels = [str(ver) if is_model else "rules_only" for _, is_model, ver in rows]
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
    }


def summarise(
    decisions: Sequence[Record], dlq: Sequence[Record], expect_unique: int | None
) -> dict[str, Any]:
    unique = len({value["uetr"] for value, _ in decisions})
    latencies = np.array(
        [
            value["decided_at_wall"] - int(headers["rg-sent-at"])
            for value, headers in decisions
            if "rg-sent-at" in headers
        ],
        dtype=np.float64,
    )
    latency = None
    if latencies.size:
        latency = {"count": int(latencies.size), "max": float(latencies.max())} | {
            f"p{q}": round(float(np.percentile(latencies, q)), 1) for q in (50, 95, 99)
        }
    return {
        "decisions_total": len(decisions),
        "unique_uetrs": unique,
        "duplicate_decisions": len(decisions) - unique,
        "expected_unique": expect_unique,
        "lost": None if expect_unique is None else expect_unique - unique,
        "decisions_by_outcome": dict(Counter(value["decision"] for value, _ in decisions)),
        "dlq_total": len(dlq),
        "dlq_by_code": dict(Counter(value["error_code"] for value, _ in dlq)),
        "latency_ms": latency,
        "gaps": _gaps(decisions),
    }


def _headers(raw: Any) -> dict[str, str]:
    pairs = raw.items() if isinstance(raw, dict) else (raw or [])
    return {k: v.decode() if isinstance(v, bytes) else v for k, v in pairs if v is not None}


def collect(
    bootstrap: str, run_id: str, expect_unique: int | None, idle_s: float, timeout_s: float
) -> dict[str, Any]:
    """Read decisions and DLQ records for run_id from the start of both topics.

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
