"""Reference features (spec 8.2): a plain, readable pass over payments in (event_time_ms, uetr)
order with per-account state. Slow on purpose and the source of truth for features.v1.yaml; the
polars (M3) and Kafka Streams (M4) implementations are checked against it.
"""

import math
import re
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from rg_common.features import FeatureSpec, load_feature_spec

DAY_MS = 86_400_000
SECS_30D = 2_592_000.0
SECS_90D = 7_776_000.0
TOKENS = re.compile(r"[^A-Z0-9]+")
INPUT_COLUMNS = [
    "uetr", "event_ms", "amount_cents", "debtor_account", "debtor_agent",
    "creditor_account", "creditor_agent", "remittance_text",
]  # fmt: skip


@dataclass
class _Account:
    first_seen: int
    sent: deque[tuple[int, int, str, bool]] = field(default_factory=deque)  # 24h: t, cents, to, new
    received: deque[tuple[int, int, str]] = field(default_factory=deque)  # 24h: t, cents, from
    last50: deque[int] = field(default_factory=lambda: deque(maxlen=50))
    last_sent: int | None = None
    last_received: int | None = None


def _prune(events: deque[Any], oldest: int) -> None:
    while events and events[0][0] < oldest:
        events.popleft()


class FeatureState:
    """Feature state for one ordered stream; process() takes payments one at a time."""

    def __init__(self, spec: FeatureSpec | None = None) -> None:
        self.spec = spec or load_feature_spec()
        self.h1 = self.spec.windows_ms["1h"]
        self.h24 = self.spec.windows_ms["24h"]
        self.d90 = self.spec.windows_ms["90d"]
        self.tz = ZoneInfo(self.spec.timezone)
        self.accounts: dict[str, _Account] = {}
        self.pairs: dict[tuple[str, str], deque[int]] = {}  # payment times within 90 days
        self.pair_last: dict[tuple[str, str], int] = {}
        self._last_key: tuple[int, str] | None = None

    def _account(self, account_id: str, t: int) -> _Account:
        if account_id not in self.accounts:
            self.accounts[account_id] = _Account(first_seen=t)  # this payment included
        return self.accounts[account_id]

    def process(self, p: Mapping[str, Any]) -> list[float]:
        t, uetr, cents = int(p["event_ms"]), str(p["uetr"]), int(p["amount_cents"])
        if self._last_key is not None and (t, uetr) <= self._last_key:
            raise ValueError(
                "payments must arrive in strictly increasing (event_time_ms, uetr) order"
            )
        self._last_key = (t, uetr)
        debtor_id, creditor_id = str(p["debtor_account"]), str(p["creditor_account"])
        d = self._account(debtor_id, t)
        c = self._account(creditor_id, t)
        for events in (d.sent, d.received, c.sent, c.received):
            _prune(events, t - self.h24)
        pair_key = (debtor_id, creditor_id)
        pair = self.pairs.setdefault(pair_key, deque())
        while pair and pair[0] < t - self.d90:
            pair.popleft()

        hour = datetime.fromtimestamp(t / 1000, UTC).astimezone(self.tz).hour
        tokens = set(TOKENS.split((p["remittance_text"] or "").upper()))
        sent_1h = sum(1 for e in d.sent if e[0] >= t - self.h1)
        sent_24h_cents = sum(e[1] for e in d.sent)
        received_1h_cents = sum(e[1] for e in d.received if e[0] >= t - self.h1)
        new_payee = not pair
        row = [
            math.log1p(cents / 100),
            float(cents % 10_000 == 0),
            float(hour),
            float(hour <= 5),
            float(p["debtor_agent"] != p["creditor_agent"]),
            float(bool(tokens & self.spec.remit_keywords)),
            float(sent_1h),
            float(len(d.sent)),
            math.log1p(sent_24h_cents / 100),
            cents / median(d.last50) if len(d.last50) >= 3 else -1.0,
            float(new_payee),
            float(len({e[2] for e in d.sent if e[3]})),
            float(len({e[2] for e in d.sent})),
            min((t - d.last_sent) / 1000, SECS_30D) if d.last_sent is not None else -1.0,
            min((t - d.first_seen) / DAY_MS, 365.0),
            math.log1p(received_1h_cents / 100),
            min((t - d.last_received) / 1000, SECS_30D) if d.last_received is not None else -1.0,
            min(sum(e[1] for e in d.received) / (sent_24h_cents + cents), 10.0),
            float(sum(1 for e in c.received if e[0] >= t - self.h1)),
            float(len(c.received)),
            float(len({e[2] for e in c.received})),
            min((t - c.first_seen) / DAY_MS, 365.0),
            float(sum(1 for e in c.sent if e[0] >= t - self.h1)),
            float(len(pair)),
            min((t - self.pair_last[pair_key]) / 1000, SECS_90D)
            if pair_key in self.pair_last
            else -1.0,
        ]

        d.sent.append((t, cents, creditor_id, new_payee))
        d.last50.append(cents)
        d.last_sent = t
        c.received.append((t, cents, debtor_id))
        c.last_received = t
        pair.append(t)
        self.pair_last[pair_key] = t
        return row


def reference_rows(payments: Iterable[Mapping[str, Any]]) -> Iterable[tuple[str, list[float]]]:
    state = FeatureState()
    for p in payments:
        yield str(p["uetr"]), state.process(p)


def reference_features(payments: pl.DataFrame) -> pl.DataFrame:
    """uetr plus the 25 features (float64, spec order) for payments sorted by (event_ms, uetr)."""
    names = load_feature_spec().names
    uetrs: list[str] = []
    rows: list[list[float]] = []
    for uetr, row in reference_rows(payments.select(INPUT_COLUMNS).iter_rows(named=True)):
        uetrs.append(uetr)
        rows.append(row)
    columns = list(zip(*rows, strict=True)) if rows else [()] * len(names)
    return pl.DataFrame(
        {"uetr": uetrs} | {name: list(col) for name, col in zip(names, columns, strict=True)},
        schema={"uetr": pl.String} | dict.fromkeys(names, pl.Float64),
    )
