"""Brute-force feature definitions for tests: each feature read straight off features.v1.yaml.

O(n^2) on purpose: for payment i it re-scans every earlier payment j < i (the stream is
already in (event_time_ms, uetr) order). Slow, obvious and independent of the reference's
incremental state, so agreement between the two means something.
"""

import math
import re
from datetime import UTC, datetime
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

H1, H24, D90 = 3_600_000, 86_400_000, 7_776_000_000
DAY = 86_400_000
KEYWORDS = {"INVESTMENT", "SAFE", "URGENT", "CRYPTO", "BITCOIN", "PRIZE", "LOTTERY", "REFUND"}
TZ = ZoneInfo("America/Toronto")


def _secs_since(now: int, times: list[int], cap: float) -> float:
    return min((now - max(times)) / 1000, cap) if times else -1.0


def oracle(stream: list[dict[str, Any]]) -> list[list[float]]:
    rows: list[list[float]] = []
    new_payee: list[int] = []  # dbt_new_payee of each earlier payment
    for i, p in enumerate(stream):
        t, d, c, cents = (
            p["event_ms"],
            p["debtor_account"],
            p["creditor_account"],
            p["amount_cents"],
        )
        earlier = stream[:i]

        def within(q: dict[str, Any], window: int, t: int = t) -> bool:
            return bool(q["event_ms"] >= t - window)

        sent = [q for q in earlier if q["debtor_account"] == d]
        received = [q for q in earlier if q["creditor_account"] == d]
        to_creditor = [q for q in earlier if q["creditor_account"] == c]
        from_creditor = [q for q in earlier if q["debtor_account"] == c]
        pair = [q for q in sent if q["creditor_account"] == c]
        hour = datetime.fromtimestamp(t / 1000, UTC).astimezone(TZ).hour
        tokens = set(re.split(r"[^A-Z0-9]+", (p["remittance_text"] or "").upper())) - {""}
        last50 = [q["amount_cents"] for q in sent][-50:]

        def first_seen(account: str, t: int = t, i: int = i) -> int:
            return int(
                min(
                    q["event_ms"]
                    for q in stream[: i + 1]
                    if account in (q["debtor_account"], q["creditor_account"])
                )
            )

        sent_24 = [q for q in sent if within(q, H24)]
        new_flag = int(not [q for q in pair if within(q, D90)])
        row = [
            math.log1p(cents / 100),
            float(cents % 10_000 == 0),
            float(hour),
            float(hour <= 5),
            float(p["debtor_agent"] != p["creditor_agent"]),
            float(bool(tokens & KEYWORDS)),
            float(len([q for q in sent if within(q, H1)])),
            float(len(sent_24)),
            math.log1p(sum(q["amount_cents"] for q in sent_24) / 100),
            cents / median(last50) if len(last50) >= 3 else -1.0,
            float(new_flag),
            float(len({q["creditor_account"] for q in sent_24 if new_payee[stream.index(q)]})),
            float(len({q["creditor_account"] for q in sent_24})),
            _secs_since(t, [q["event_ms"] for q in sent], 2_592_000.0),
            min((t - first_seen(d)) / DAY, 365.0),
            math.log1p(sum(q["amount_cents"] for q in received if within(q, H1)) / 100),
            _secs_since(t, [q["event_ms"] for q in received], 2_592_000.0),
            min(
                sum(q["amount_cents"] for q in received if within(q, H24))
                / (sum(q["amount_cents"] for q in sent_24) + cents),
                10.0,
            ),
            float(len([q for q in to_creditor if within(q, H1)])),
            float(len([q for q in to_creditor if within(q, H24)])),
            float(len({q["debtor_account"] for q in to_creditor if within(q, H24)})),
            min((t - first_seen(c)) / DAY, 365.0),
            float(len([q for q in from_creditor if within(q, H1)])),
            float(len([q for q in pair if within(q, D90)])),
            _secs_since(t, [q["event_ms"] for q in pair], 7_776_000.0),
        ]
        new_payee.append(new_flag)
        rows.append(row)
    return rows
