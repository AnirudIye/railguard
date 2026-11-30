"""rg-sim inject: re-send duplicates and send malformed messages after a replay (spec 7.5, 13.1).

Duplicates are byte-identical re-sends of the run's first payments. Malformed messages cycle
through the golden invalid samples, whose expected DLQ codes come from expected.json.
"""

import json
from collections import Counter
from typing import Any

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.replay import INBOUND_TOPIC, Message, Run, Sender, payment_messages

SAMPLES = CONTRACTS_DIR / "samples" / "pacs008"


def duplicate_messages(run: Run, count: int) -> list[Message]:
    return list(payment_messages(run.payments.head(count)))


def malformed_messages(count: int) -> list[tuple[str, bytes, str]]:
    """(sample name, bytes, expected error code), cycling the DLQ samples in name order."""
    expected = json.loads((SAMPLES / "expected.json").read_text())
    dlq = sorted((name, e["error_code"]) for name, e in expected.items() if e["outcome"] == "DLQ")
    picks = [dlq[i % len(dlq)] for i in range(count)]
    return [(name, (SAMPLES / name).read_bytes(), code) for name, code in picks]


def inject(run: Run, bootstrap: str, duplicates: int, malformed: int) -> dict[str, Any]:
    sender = Sender(bootstrap, run.run_id)
    resent = duplicate_messages(run, duplicates)
    for key, value, timestamp_ms in resent:
        sender.send(INBOUND_TOPIC, key, value, timestamp_ms)
    bad = malformed_messages(malformed)
    last_event_ms = int(run.payments["event_ms"].max())  # type: ignore[arg-type]
    for _, value, _ in bad:
        sender.send(INBOUND_TOPIC, "unknown", value, last_event_ms)
    return {
        "duplicates": len(resent),
        "malformed": len(bad),
        "malformed_by_code": dict(Counter(code for _, _, code in bad)),
    } | sender.close()
