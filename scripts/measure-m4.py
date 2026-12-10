"""M4 measurements against the live stack (M4 plan Task 9). Synthetic data only.

partitions: produces a parity fixture (rg-features export-fixture) to payments.inbound.v1 and
compares each decision's 25 features with the reference, giving the 6-partition mismatch rate
(spec 8.3). The scorer's state must start empty (make reset, then make up), because the fixture's
expected features start cold.

latency: replays sim-days of a run at a steady rate while a consumer times each decision by the
host clock (receipt minus rg-sent-at). The collector's latency subtracts a host time from the
container's decided_at_wall, which the Colima VM's clock skews.
"""

import argparse
import gzip
import json
import statistics
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from confluent_kafka import Consumer, Producer

from rg_common.features import load_feature_spec
from rg_sim.replay import load_run, replay

INTEGER_FEATURES = {
    "is_round_amount", "hour_local", "is_night", "cross_institution", "remit_keyword",
    "dbt_out_count_1h", "dbt_out_count_24h", "dbt_new_payee", "dbt_new_payees_24h",
    "dbt_distinct_payees_24h", "cdt_in_count_1h", "cdt_in_count_24h", "cdt_distinct_senders_24h",
    "cdt_out_count_1h", "pair_count_90d",
}  # fmt: skip


def lines(path: Path) -> list[dict[str, Any]]:
    text = (
        path.read_text()
        if path.exists()
        else gzip.decompress(Path(f"{path}.gz").read_bytes()).decode()
    )
    return [json.loads(line) for line in text.splitlines()]


def decisions_consumer(bootstrap: str) -> Consumer:
    """A consumer at the end of payments.decisions.v1, assigned before anything is produced."""
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": f"measure-{uuid.uuid4()}",
            "auto.offset.reset": "latest",
            "isolation.level": "read_committed",
        }
    )
    consumer.subscribe(["payments.decisions.v1"])
    deadline = time.monotonic() + 30
    while not consumer.assignment() and time.monotonic() < deadline:
        consumer.poll(0.5)
    return consumer


def run_id(message: Any) -> str | None:
    for key, value in message.headers() or []:
        if key == "rg-run-id":
            return value.decode() if isinstance(value, bytes) else value
    return None


def partitions(fixture: Path, bootstrap: str, timeout: float, rate: float) -> dict[str, Any]:
    events, expected = lines(fixture / "events.jsonl"), lines(fixture / "expected.jsonl")
    names = load_feature_spec().names
    want = {row["uetr"]: row["features"] for row in expected}
    tag = f"partitions-{uuid.uuid4().hex[:8]}"
    consumer = decisions_consumer(bootstrap)
    producer = Producer(
        {"bootstrap.servers": bootstrap, "enable.idempotence": True, "linger.ms": 5}
    )
    started = time.monotonic()
    for i, e in enumerate(events):
        if rate > 0:  # pace the payments; 0 sends them as one burst
            ahead = i / rate - (time.monotonic() - started)
            if ahead > 0:
                time.sleep(ahead)
        headers: list[tuple[str, str | bytes | None]] = [
            ("rg-run-id", tag),
            ("rg-sent-at", str(time.time_ns() // 1_000_000)),
        ]
        producer.produce(
            "payments.inbound.v1",
            key=e["key"],
            value=e["xml"].encode(),
            timestamp=e["event_ms"],
            headers=headers,
        )
        producer.poll(0)
    send_s = time.monotonic() - started  # the paced loop, first send to last
    producer.flush()
    got: dict[str, list[float]] = {}
    scores: dict[str, float | None] = {}
    deadline = time.monotonic() + timeout
    while len(got) < len(want) and time.monotonic() < deadline:
        message = consumer.poll(1.0)
        if message is not None and not message.error() and run_id(message) == tag:
            decision = json.loads(message.value() or b"{}")
            got[decision["uetr"]] = decision["features"]
            scores[decision["uetr"]] = decision.get("score")
    consumer.close()
    by_feature: dict[str, int] = {}
    mismatched = 0
    for uetr, expected_row in want.items():
        actual = got.get(uetr)
        if actual is None:
            continue
        bad = [
            name
            for name, a, w in zip(names, actual, expected_row, strict=True)
            if (a != w if name in INTEGER_FEATURES else abs(a - w) > 1e-12 + 1e-9 * abs(w))
        ]
        mismatched += bool(bad)
        for name in bad:
            by_feature[name] = by_feature.get(name, 0) + 1
    impact = score_impact(fixture, scores)
    return impact | {
        "payments": len(want),
        "decisions": len(got),
        "mismatched_payments": mismatched,
        "mismatch_rate": mismatched / len(got) if got else None,
        "rate": rate or "burst",
        "send_s": round(send_s, 3),
        "achieved_rate": (len(events) - 1) / send_s if send_s > 0 else None,
        "by_feature": dict(sorted(by_feature.items(), key=lambda kv: -kv[1])),
    }


def score_impact(fixture: Path, scores: dict[str, float | None]) -> dict[str, Any]:
    """With scored.jsonl (rg-train score-fixture) and model_meta.json beside it: how many live
    scores differ from the score of the exact features, and how many cross the hold threshold."""
    scored, meta_path = fixture / "scored.jsonl", fixture / "model_meta.json"
    if not scored.exists() or not meta_path.exists():
        return {}
    t_hold = json.loads(meta_path.read_text())["t_hold"]
    exact = {row["uetr"]: row["calibrated"] for row in lines(scored)}
    pairs = [(scores[u], exact[u]) for u in exact if scores.get(u) is not None]
    changed = sum(abs(a - b) > 1e-12 for a, b in pairs)
    flipped = sum((a >= t_hold) != (b >= t_hold) for a, b in pairs)
    return {
        "scored": len(pairs),
        "scores_changed": changed,
        "hold_decisions_flipped": flipped,
        "hold_flip_rate": flipped / len(pairs) if pairs else None,
        "exact_hold_rate": sum(b >= t_hold for _, b in pairs) / len(pairs) if pairs else None,
    }


def latency(
    run_dir: Path, from_day: int, to_day: int, rate: float, bootstrap: str
) -> dict[str, Any]:
    run = load_run(run_dir)
    consumer = decisions_consumer(bootstrap)
    samples: list[float] = []
    done = threading.Event()

    def consume() -> None:
        while not done.is_set():
            message = consumer.poll(0.5)
            if message is not None and not message.error() and run_id(message) == run.run_id:
                sent = dict(message.headers() or []).get("rg-sent-at")
                if sent is not None:
                    samples.append(time.time_ns() / 1e6 - int(sent))

    reader = threading.Thread(target=consume, daemon=True)
    reader.start()
    started = time.monotonic()
    result = replay(
        run,
        bootstrap,
        speed=None,
        rate=rate,
        from_day=from_day,
        to_day=to_day,
        validate_fraction=0.0,
    )
    produced = result["produced"]
    deadline = time.monotonic() + 120
    while len(samples) < produced and time.monotonic() < deadline:
        time.sleep(0.5)
    done.set()
    reader.join()
    consumer.close()
    ordered = sorted(samples)
    return {
        "payments": produced,
        "decisions": len(samples),
        "rate": rate,
        "seconds": round(time.monotonic() - started, 1),
        "p50_ms": round(statistics.median(ordered), 1),
        "p95_ms": round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 1),
        "p99_ms": round(ordered[min(len(ordered) - 1, int(0.99 * len(ordered)))], 1),
        "max_ms": round(ordered[-1], 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=["partitions", "latency"])
    parser.add_argument("--bootstrap", default="127.0.0.1:9094")
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--from-day", type=int, default=10)
    parser.add_argument("--to-day", type=int, default=10)
    parser.add_argument("--rate", type=float, default=200.0)
    parser.add_argument("--timeout", type=float, default=900.0)
    args = parser.parse_args()
    if args.what == "partitions":
        out = partitions(args.fixture, args.bootstrap, args.timeout, args.rate)
    else:
        out = latency(args.run, args.from_day, args.to_day, args.rate, args.bootstrap)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
