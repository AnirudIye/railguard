"""Money mule rings (spec 3.5, 7.5).

Real-world pattern: mules are accounts that receive stolen funds and pass them on within
minutes, often through a chain of other mules and across banks, keeping a small cut each time,
until a cash-out account withdraws them. Many mule accounts are freshly opened.

Here each ring has 3-15 members, about half of them accounts opened during the run, plus a
cash-out account at another institution. Proceeds arriving at a member hop on: each hop
forwards 80-98% of what it received, 5-90 minutes later, split into 1-3 payments, for 2-4
hops, then reach the cash-out account. Every hop payment is labelled MULE. Structuring rings
(spec 7.7) forward in pieces just under the R001 threshold instead; see structuring.py. No hop
sends more than it received.
"""

from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt
import polars as pl

from rg_sim.behaviour import EVENT_SCHEMA
from rg_sim.config import SimConfig
from rg_sim.population import Population

Ints = npt.NDArray[np.int64]
MINUTE_MS = 60_000
HOP_REMITTANCE = ["TRANSFER", "SEND", "FOR YOU", None]
FRAUD_SCHEMA = EVENT_SCHEMA | {
    "gt_is_fraud": pl.Boolean,
    "gt_fraud_type": pl.String,
    "gt_scenario_id": pl.String,
}
# Rows for fraud_frame: (event_ms, payer, payee, amount_cents, remit, fraud_type, scenario_id)
FraudRow = tuple[int, int, int, int, str | None, str, str]


@dataclass(frozen=True)
class Ring:
    ring_id: int
    members: Ints
    cash_out: int
    structuring: bool = False

    def open_members(self, pop: Population, day: int) -> Ints:
        return self.members[pop.open_day[self.members] <= day]


@dataclass
class IncidentLog:
    """Incidents started so far (including ones that moved no money) and ATO compromise times."""

    counts: Counter[str] = field(default_factory=Counter)
    compromised_at: dict[int, int] = field(default_factory=dict)

    def next_id(self, kind: str) -> str:
        self.counts[kind] += 1
        prefix = {"ATO": "ATO", "STRUCTURING": "STR"}.get(kind, "APP")
        return f"{prefix}-{self.counts[kind]:06d}"


def fraud_frame(rows: list[FraudRow]) -> pl.DataFrame:
    columns: list[tuple[object, ...]] = list(zip(*rows, strict=True)) if rows else [()] * 7
    return pl.DataFrame(
        {
            "event_ms": columns[0],
            "payer": columns[1],
            "payee": columns[2],
            "amount_cents": columns[3],
            "payment_type": ["FRAUD"] * len(rows),
            "remit": columns[4],
            "gt_is_fraud": [True] * len(rows),
            "gt_fraud_type": columns[5],
            "gt_scenario_id": columns[6],
        },
        schema=FRAUD_SCHEMA,
    )


def split_cents(rng: np.random.Generator, total: int, parts: int) -> list[int]:
    """total split into `parts` random positive integer amounts that add up exactly."""
    parts = max(1, min(parts, total))
    cuts: Ints = np.empty(0, dtype=np.int64)
    if parts > 1:
        # An int population lets numpy sample without building an array of every cent.
        cuts = np.sort(rng.choice(total - 1, size=parts - 1, replace=False) + 1)
    edges = np.concatenate([[0], cuts, [total]]).astype(np.int64)
    return [int(x) for x in np.diff(edges)]


def structuring_pieces(rng: np.random.Generator, budget: int, threshold_cents: int) -> list[int]:
    """Payments of 90-99% of threshold_cents that add up to at most budget (spec 7.7). A budget too
    small for one of them isn't forwarded: staying just under the threshold is the pattern."""
    low = int(0.90 * threshold_cents)
    if budget < low:
        return []
    count = max(1, int(budget // (0.945 * threshold_cents)))
    high = min(int(0.99 * threshold_cents), budget // count)
    return [int(x) for x in rng.integers(low, high + 1, size=count)]


def build_rings(pop: Population, rng: np.random.Generator, config: SimConfig) -> list[Ring]:
    """config.fraud.mule_rings rings; members are never reused across rings."""
    low, high = config.fraud.mule_ring_size
    initial = config.accounts.retail + config.accounts.business
    new_pool = list(rng.permutation(np.arange(initial, pop.n)))
    retail_pool = list(rng.permutation(np.arange(config.accounts.retail)))
    rings: list[Ring] = []
    for ring_id in range(1, config.fraud.mule_rings + 1):
        size = int(rng.integers(low, high + 1))
        fresh = [new_pool.pop() for _ in range(min(size // 2, len(new_pool)))]
        # A tiny test world may not hold every ring: stop once a ring plus cash-out won't fit.
        if len(fresh) + len(retail_pool) < low + 1:
            break
        existing = [retail_pool.pop() for _ in range(min(size - len(fresh), len(retail_pool) - 1))]
        members = rng.permutation(np.array(fresh + existing, dtype=np.int64))
        home = pop.institution[members[0]]
        cash_out = next(
            i for i in reversed(range(len(retail_pool))) if pop.institution[retail_pool[i]] != home
        )
        rings.append(Ring(ring_id, members, int(retail_pool.pop(cash_out))))
    return rings


def forward_chain(
    ring: Ring,
    pop: Population,
    entry: int,
    start_ms: int,
    amount_cents: int,
    rng: np.random.Generator,
    *,
    day: int,
    scenario_id: str,
    threshold_cents: int = 0,
) -> pl.DataFrame:
    """The hop payments that move amount_cents from `entry` through the ring to cash-out."""
    structuring = ring.structuring
    fraud_type = "STRUCTURING" if structuring else "MULE"
    hops = int(rng.integers(3, 7)) if structuring else int(rng.integers(2, 5))
    members = ring.open_members(pop, day)
    frontier = [(entry, amount_cents, start_ms)]
    rows: list[FraudRow] = []
    for hop in range(hops):
        last = hop == hops - 1
        following: list[tuple[int, int, int]] = []
        for account, received, arrived in frontier:
            if structuring:
                # The entry keeps a cut; later hops pass their piece on whole or a little smaller.
                budget = int(received * rng.uniform(0.80, 0.98)) if hop == 0 else received
                amounts = structuring_pieces(rng, budget, threshold_cents)
            else:
                forwarded = int(received * rng.uniform(0.80, 0.98))
                if forwarded < 1:
                    continue
                amounts = split_cents(rng, forwarded, int(rng.integers(1, 4)))
            others = members[members != account]
            for amount in amounts:
                target = ring.cash_out if last or others.size == 0 else int(rng.choice(others))
                sent = arrived + int(rng.integers(5 * MINUTE_MS, 90 * MINUTE_MS + 1))
                remit = HOP_REMITTANCE[int(rng.integers(len(HOP_REMITTANCE)))]
                rows.append((sent, account, target, amount, remit, fraud_type, scenario_id))
                if target != ring.cash_out:
                    following.append((target, amount, sent))
        frontier = following
        if not frontier:
            break
    return fraud_frame(rows)
