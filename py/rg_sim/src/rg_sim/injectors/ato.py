"""Account takeover (ATO) (spec 3.5, 7.5).

Real-world pattern: a criminal gains control of a real customer's account and drains it to
new payees (mule accounts) the customer has never paid, often in several quick payments and
often at night, before the customer notices.

Here each month each open account is compromised with probability ato_monthly_prob. Between
2 and 48 hours later (preferring night-time), it makes 1-6 payments a few minutes apart to 1-3
entry accounts of one mule ring that it has never paid, totalling 50-95% of its balance at the
start of the compromise day (at most fraud.ato_max_drain_cents), with short generic remittance
text. Those payments are labelled
ATO; the proceeds then move through the ring (MULE or STRUCTURING hops).
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import numpy.typing as npt
import polars as pl

from rg_sim.behaviour import DAY_MS, DAYS_PER_MONTH, HOUR_MS
from rg_sim.config import SimConfig
from rg_sim.injectors.mule import (
    MINUTE_MS,
    FraudRow,
    IncidentLog,
    Ring,
    forward_chain,
    fraud_frame,
    split_cents,
)
from rg_sim.population import Population

GENERIC_REMITTANCE = ["PAYMENT", "TRANSFER", "THANKS", "SENT", None]
NIGHT_PREFERENCE = 0.7


def daily_probability(monthly: float) -> float:
    return float(1.0 - (1.0 - monthly) ** (1.0 / DAYS_PER_MONTH))


def unpaid_entries(pop: Population, victim: int, ring: Ring, day: int) -> npt.NDArray[np.int64]:
    """Open ring members the victim has never paid (not in its payee pools), excluding itself."""
    known = set(pop.friends[victim].tolist()) | set(pop.merchants[victim].tolist())
    known |= set(pop.suppliers[victim].tolist()) | {victim}
    members = ring.open_members(pop, day)
    return members[[m not in known for m in members.tolist()]]


def ato_incidents(
    day: int,
    pop: Population,
    balances: npt.NDArray[np.int64],
    rings: list[Ring],
    rng: np.random.Generator,
    config: SimConfig,
    tz: ZoneInfo,
    log: IncidentLog,
    threshold_cents: int = 0,
) -> pl.DataFrame:
    day_ms = int((config.start + timedelta(days=day)).timestamp() * 1000)
    open_now = np.flatnonzero(pop.open_day <= day)
    victims = open_now[rng.random(open_now.size) < daily_probability(config.fraud.ato_monthly_prob)]
    rows: list[FraudRow] = []
    chains: list[pl.DataFrame] = []
    for victim in victims.tolist():
        scenario = log.next_id("ATO")
        compromised = day_ms + int(rng.integers(0, DAY_MS))
        log.compromised_at.setdefault(victim, compromised)
        usable = [r for r in rings if r.open_members(pop, day).size > 0]
        if balances[victim] < 100 or not usable:
            continue  # nothing to drain, or nowhere to send it
        ring = usable[int(rng.integers(len(usable)))]
        candidates = unpaid_entries(pop, victim, ring, day)
        if candidates.size == 0:
            continue
        entries = rng.choice(
            candidates, size=min(int(rng.integers(1, 4)), candidates.size), replace=False
        )
        drain = int(balances[victim] * rng.uniform(0.50, 0.95))
        total = min(drain, config.fraud.ato_max_drain_cents)
        amounts = split_cents(rng, total, min(int(rng.integers(1, 7)), max(1, total // 100)))
        options = compromised + rng.integers(2 * HOUR_MS, 48 * HOUR_MS + 1, size=8)
        night = [
            int(t) for t in options if datetime.fromtimestamp(t / 1000, UTC).astimezone(tz).hour < 6
        ]
        sent = night[0] if night and rng.random() < NIGHT_PREFERENCE else int(options[0])
        remit = GENERIC_REMITTANCE[int(rng.integers(len(GENERIC_REMITTANCE)))]
        for i, amount in enumerate(amounts):
            if i:
                sent += int(rng.integers(1 * MINUTE_MS, 15 * MINUTE_MS + 1))
            entry = int(entries[i % entries.size])
            rows.append((sent, victim, entry, amount, remit, "ATO", scenario))
            chains.append(
                forward_chain(
                    ring,
                    pop,
                    entry,
                    sent,
                    amount,
                    rng,
                    day=day,
                    scenario_id=scenario,
                    threshold_cents=threshold_cents,
                )
            )
    return pl.concat([fraud_frame(rows), *chains])
