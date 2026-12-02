"""Authorised push payment (APP) scams (spec 3.5, 7.5).

Real-world pattern: the real customer is tricked (a fake investment, a fake invoice, a fake
"move your money to a safe account" call) into paying a new payee themselves. The payments look
normal apart from the new payee, an unusual amount and the timing.

Here each month each open retail account is scammed with probability app_scam_monthly_prob. It
makes 1-3 daytime payments (local 09:00-18:59) to one new payee, a mule ring member, each 3-20
times its median payment, rounded to a whole $100 half the time, with remittance text from the
spec's three templates. Those payments are labelled APP_SCAM; the proceeds then move through
the ring.
"""

from datetime import timedelta
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from rg_sim.behaviour import HOUR_MS, utc_hour_weights
from rg_sim.config import SimConfig
from rg_sim.injectors.ato import daily_probability, unpaid_entries
from rg_sim.injectors.mule import FraudRow, IncidentLog, Ring, forward_chain, fraud_frame
from rg_sim.population import Population

APP_TEMPLATES = ("INVESTMENT", "INVOICE PAYMENT", "SAFE ACCOUNT TRANSFER")
DAYTIME = np.array([1.0 if 9 <= h <= 18 else 0.0 for h in range(24)])


def app_incidents(
    day: int,
    pop: Population,
    rings: list[Ring],
    rng: np.random.Generator,
    config: SimConfig,
    tz: ZoneInfo,
    log: IncidentLog,
    threshold_cents: int = 0,
) -> pl.DataFrame:
    day_start = config.start + timedelta(days=day)
    day_ms = int(day_start.timestamp() * 1000)
    daytime = utc_hour_weights(day_start, tz, DAYTIME)
    retail = np.flatnonzero((pop.open_day <= day) & ~pop.is_business)
    victims = retail[
        rng.random(retail.size) < daily_probability(config.fraud.app_scam_monthly_prob)
    ]
    rows: list[FraudRow] = []
    chains: list[pl.DataFrame] = []
    for victim in victims.tolist():
        scenario = log.next_id("APP_SCAM")
        usable = [r for r in rings if r.open_members(pop, day).size > 0]
        if not usable:
            continue
        ring = usable[int(rng.integers(len(usable)))]
        candidates = unpaid_entries(pop, victim, ring, day)
        if candidates.size == 0:
            continue
        payee = int(rng.choice(candidates))
        median = float(np.exp(pop.purchase_mu[victim]))
        template = APP_TEMPLATES[int(rng.integers(len(APP_TEMPLATES)))]
        hours = np.sort(rng.choice(24, size=int(rng.integers(1, 4)), p=daytime))
        for hour in hours.tolist():
            amount = median * rng.uniform(3, 20)
            rounded = round(amount / 10_000) * 10_000
            if rng.random() < 0.5 and 3 * median <= rounded <= 20 * median:
                amount = rounded
            cents = max(100, int(round(amount)))
            sent = day_ms + hour * HOUR_MS + int(rng.integers(0, HOUR_MS))
            rows.append((sent, victim, payee, cents, template, "APP_SCAM", scenario))
            chains.append(
                forward_chain(
                    ring,
                    pop,
                    payee,
                    sent,
                    cents,
                    rng,
                    day=day,
                    scenario_id=scenario,
                    threshold_cents=threshold_cents,
                )
            )
    return pl.concat([fraud_frame(rows), *chains])
