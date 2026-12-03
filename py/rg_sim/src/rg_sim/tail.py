"""rg-sim tail: print decisions as they arrive, one line each (spec 7.1)."""

import json
import uuid
from collections.abc import Mapping
from typing import Any

from confluent_kafka import Consumer


def format_decision(decision: Mapping[str, Any]) -> str:
    cents = int(decision["amount_cents"])
    return " ".join(
        [
            decision["event_time"][:10],
            decision["event_time"][11:16],
            decision["uetr"][:8],
            f"{decision['decision']:<5}",
            f"${cents // 100:,}.{cents % 100:02d}".rjust(15),
            " ".join(decision["rules_fired"]) or "-",
            " ".join(decision["reasons"]) or "-",
            *(
                [
                    f"{decision['score']:.4f}",
                    f"{decision['model_name']}:v{decision['model_version']}",
                ]
                if decision.get("score") is not None
                else []
            ),
            decision["mode"],
        ]
    )


def tail(bootstrap: str, topic: str, max_records: int | None, from_beginning: bool) -> None:
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": f"rg-tail-{uuid.uuid4()}",
            "auto.offset.reset": "earliest" if from_beginning else "latest",
            "isolation.level": "read_committed",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([topic])
    printed = 0
    try:
        while max_records is None or printed < max_records:
            message = consumer.poll(1.0)
            if message is None or message.error() or message.value() is None:
                continue
            value = json.loads(message.value() or b"")
            print(format_decision(value) if "decision" in value else json.dumps(value), flush=True)
            printed += 1
    finally:
        consumer.close()
