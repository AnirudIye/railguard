"""Structuring drift (spec 3.5, 7.7).

Real-world pattern: criminals who learn a bank's review threshold split money into many
payments kept just under it, often through freshly recruited accounts at a bank they haven't
used before, so the usual rules stop firing.

Here, from drift.start_day on, new proceeds go to structuring rings instead of the original mule
rings. These are a batch of accounts opened in the 7 days before start_day at the institution
with the fewest mule members so far. The entry account forwards 80-98% of what it received in
pieces of 90-99% of the R001 amount threshold, and each piece moves on whole or a little smaller,
across 3-6 hops (see mule.forward_chain), labelled STRUCTURING. No hop sends more than it received,
and an amount too small for one piece stays where it is.
It should shift amount ratios, hourly counts and fan-in, and lower the champion's recall: what
the monitor must catch.

Strength (M8 A1): ATO and APP proceeds alone are small (most single payments are under one
piece), so drift.extra_proceeds_per_day adds, each drifting day, a Poisson number of batches of
money the old mule rings already cashed out: an old ring's cash-out account sends 4-12 times the
threshold through a structuring ring, the same way (pieces, 3-6 hops), labelled STRUCTURING.
"""

from collections import Counter
from datetime import timedelta

import numpy as np
import polars as pl

from rg_sim.behaviour import DAY_MS
from rg_sim.config import SimConfig
from rg_sim.injectors.mule import IncidentLog, Ring, forward_chain, fraud_frame
from rg_sim.population import Population

STRUCTURING_RINGS = 2
MAX_STRUCTURING_RING = 8


def recruit_structuring_rings(
    pop: Population, rings: list[Ring], rng: np.random.Generator, config: SimConfig
) -> list[Ring]:
    """The structuring rings, or none when drift is off or starts after the run ends."""
    if not config.drift.enabled or config.drift.start_day > config.days:
        return []
    old_mules = np.concatenate([r.members for r in rings]) if rings else np.empty(0, np.int64)
    used = set(old_mules.tolist()) | {r.cash_out for r in rings}
    # sim days start_day-7 .. start_day-1 are 0-based days start_day-8 .. start_day-2
    first, last = config.drift.start_day - 8, config.drift.start_day - 2
    window = [
        a
        for a in np.flatnonzero((pop.open_day >= first) & (pop.open_day <= last)).tolist()
        if a not in used
    ]
    low = config.fraud.mule_ring_size[0]
    by_institution: dict[int, list[int]] = {}
    for account in window:
        by_institution.setdefault(int(pop.institution[account]), []).append(account)
    eligible = [i for i, accounts in by_institution.items() if len(accounts) >= low]
    if not eligible:
        return []
    mule_counts = Counter(pop.institution[old_mules].tolist())
    target = min(eligible, key=lambda i: (mule_counts[i], i))
    pool = list(rng.permutation(np.array(by_institution[target], dtype=np.int64)))
    cash_outs = [
        a
        for a in rng.permutation(config.accounts.retail).tolist()
        if a not in used and pop.institution[a] != target
    ]
    next_id = max((r.ring_id for r in rings), default=0) + 1
    recruited: list[Ring] = []
    for k in range(STRUCTURING_RINGS):
        size = min(int(rng.integers(low, MAX_STRUCTURING_RING + 1)), len(pool))
        if size < low or not cash_outs:
            break
        members = np.array([pool.pop() for _ in range(size)], dtype=np.int64)
        recruited.append(Ring(next_id + k, members, int(cash_outs.pop()), structuring=True))
    return recruited


def extra_proceeds(
    day: int,
    pop: Population,
    rings: list[Ring],
    structuring_rings: list[Ring],
    rng: np.random.Generator,
    config: SimConfig,
    log: IncidentLog,
    threshold_cents: int,
) -> pl.DataFrame:
    """The day's drift.extra_proceeds_per_day batches. Draws nothing at the default 0, so worlds
    that don't set it are unchanged."""
    mean = config.drift.extra_proceeds_per_day
    usable = [r for r in structuring_rings if r.open_members(pop, day).size > 0]
    if mean == 0 or not rings or not usable:
        return fraud_frame([])
    day_ms = int((config.start + timedelta(days=day)).timestamp() * 1000)
    chains = []
    for _ in range(int(rng.poisson(mean))):
        source = rings[int(rng.integers(len(rings)))].cash_out
        ring = usable[int(rng.integers(len(usable)))]
        amount = int(threshold_cents * rng.uniform(4, 12))
        chains.append(
            forward_chain(
                ring,
                pop,
                source,
                day_ms + int(rng.integers(0, DAY_MS)),
                amount,
                rng,
                day=day,
                scenario_id=log.next_id("STRUCTURING"),
                threshold_cents=threshold_cents,
            )
        )
    return pl.concat([fraud_frame([]), *chains])
