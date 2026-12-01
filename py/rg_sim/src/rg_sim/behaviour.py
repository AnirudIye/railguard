"""Normal (non-fraud) payments for one sim day (spec 7.3), vectorised with numpy.

Retail accounts receive salary from their employer and pay rent, utilities and phone bills on
fixed days; the rest of their outgoing payments are person-to-person transfers and purchases.
Business accounts pay payroll (the salaries) and suppliers. Each account's outgoing total
matches its configured daily mean. Every draw comes from the caller's seeded generator.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import numpy.typing as npt
import polars as pl

from rg_sim.config import SimConfig
from rg_sim.population import Population

Ints = npt.NDArray[np.int64]
Floats = npt.NDArray[np.float64]

HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
DAYS_PER_MONTH = 30.4
P2P_SHARE = 0.4  # of retail discretionary payments; the rest are purchases
ONE_OFF_SHARE = 0.003  # of retail discretionary payments: large one-offs, median $3,000
KNOWN_AT_START = 3  # payees each account already knows on day 0

# Relative activity by local hour 0-23: quiet overnight, peaks at lunch and early evening.
DIURNAL = np.array(
    [1.0, 0.6, 0.4, 0.3, 0.3, 0.5, 1.5, 3.0, 5.0, 6.0, 6.5, 7.5]
    + [9.0, 8.0, 6.5, 6.0, 6.5, 7.5, 9.0, 8.5, 7.0, 5.0, 3.5, 2.0]
)
PAYROLL_HOURS = np.array([1.0 if 6 <= h <= 10 else 0.0 for h in range(24)])
BILL_HOURS = np.array([1.0 if 7 <= h <= 20 else 0.0 for h in range(24)])
# Monday..Sunday, normalised to a weekly mean of 1 so daily means match the config.
RETAIL_WEEKLY = np.array([1.0, 1.0, 1.0, 1.0, 1.0, 1.4, 1.2]) / (7.6 / 7)
BUSINESS_WEEKLY = np.array([1.0, 1.0, 1.0, 1.0, 1.0, 0.15, 0.15]) / (5.3 / 7)
P2P_REMITTANCE = ["DINNER", "RENT SHARE", "GIFT", "TICKETS", "GROCERIES", None]
ONE_OFF_REMITTANCE = ["DEPOSIT", "FURNITURE", "CAR REPAIR", None]
BILLS = (("RENT", 1, "RENT"), ("UTILITY", 15, "UTILITIES"), ("PHONE", 20, "MOBILE BILL"))

EVENT_SCHEMA = {
    "event_ms": pl.Int64,
    "payer": pl.Int64,
    "payee": pl.Int64,
    "amount_cents": pl.Int64,
    "payment_type": pl.String,
    "remit": pl.String,
}


@dataclass
class PayeeState:
    """How many pool positions each account already pays; it grows as new payees appear."""

    friends: Ints
    merchants: Ints
    suppliers: Ints

    @classmethod
    def initial(cls, pop: Population) -> "PayeeState":
        return cls(
            friends=np.minimum(KNOWN_AT_START, pop.friend_count),
            merchants=np.minimum(KNOWN_AT_START, pop.merchant_count),
            suppliers=np.minimum(KNOWN_AT_START, pop.supplier_count),
        )


def utc_hour_weights(day_start: datetime, tz: ZoneInfo, local: Floats) -> Floats:
    """Weight of each UTC hour of the day, taken from the local-hour table (handles DST)."""
    weights = np.array(
        [local[(day_start + timedelta(hours=h)).astimezone(tz).hour] for h in range(24)]
    )
    return np.asarray(weights / weights.sum(), dtype=np.float64)


def _times(rng: np.random.Generator, day_ms: int, weights: Floats, m: int) -> Ints:
    hours = rng.choice(24, size=m, p=weights)
    return (day_ms + hours * HOUR_MS + rng.integers(0, HOUR_MS, size=m)).astype(np.int64)


def _frame(
    event_ms: Ints, payer: Ints, payee: Ints, amount: Ints, kind: str, remit: pl.Series
) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "event_ms": event_ms,
            "payer": payer,
            "payee": payee,
            "amount_cents": amount,
            "payment_type": [kind] * len(payer),
            "remit": remit,
        },
        schema=EVENT_SCHEMA,
    )


def _lognormal_cents(rng: np.random.Generator, mu: Floats, sigma: Floats) -> Ints:
    return np.maximum(100, np.rint(np.exp(rng.normal(mu, sigma)))).astype(np.int64)


def _pick_payees(
    rng: np.random.Generator,
    payer: Ints,
    pool: Ints,
    pool_count: Ints,
    known: Ints,
    p_new: Floats,
) -> Ints:
    """A payee per payment: usually a known one (power-law weighted toward the first few), and
    with probability p_new the next payee in the pool, which the account then knows."""
    m = len(payer)
    position = np.floor(np.maximum(known[payer], 1) * rng.random(m) ** 2).astype(np.int64)
    wants_new = rng.random(m) < p_new[payer]
    rows = np.flatnonzero(wants_new)
    if rows.size:
        rows = rows[np.argsort(payer[rows], kind="stable")]
        owners = payer[rows]
        first = np.r_[True, owners[1:] != owners[:-1]]
        rank = np.arange(rows.size) - np.maximum.accumulate(
            np.where(first, np.arange(rows.size), 0)
        )
        slot = known[owners] + rank
        usable = slot < pool_count[owners]
        position[rows[usable]] = slot[usable]
        np.add.at(known, owners[usable], 1)
    return pool[payer, position]


def _paid_today(weekday: int, dom: int, due: int) -> bool:
    """A bill due on `due` is paid that day if it's a weekday, else the following Monday."""
    return (dom == due and weekday < 5) or (weekday == 0 and 1 <= dom - due <= 2)


def normal_payments(
    day: int,
    pop: Population,
    rng: np.random.Generator,
    config: SimConfig,
    state: PayeeState,
    tz: ZoneInfo,
) -> pl.DataFrame:
    day_start = config.start + timedelta(days=day)
    day_ms = int(day_start.timestamp() * 1000)
    weekday, dom = day_start.weekday(), day_start.day
    open_now = pop.open_day <= day
    retail = open_now & ~pop.is_business
    frames: list[pl.DataFrame] = []

    # Salary: biweekly or monthly, on business days; a weekend pay date moves to the Friday before.
    if weekday < 5:
        biweekly = (day - pop.pay_anchor) % 14 == 0
        monthly = dom == pop.pay_anchor
        if weekday == 4:
            biweekly |= ((day + 1 - pop.pay_anchor) % 14 == 0) | (
                (day + 2 - pop.pay_anchor) % 14 == 0
            )
            monthly |= (dom + 1 == pop.pay_anchor) | (dom + 2 == pop.pay_anchor)
        paid = retail & (
            ((pop.pay_cycle_days == 14) & biweekly) | ((pop.pay_cycle_days == 30) & monthly)
        )
        employees = np.flatnonzero(paid)
        amount = np.rint(pop.salary_cents[employees] * (1 + rng.normal(0, 0.002, employees.size)))
        frames.append(
            _frame(
                _times(rng, day_ms, utc_hour_weights(day_start, tz, PAYROLL_HOURS), employees.size),
                pop.employer[employees],
                employees,
                np.maximum(100, amount).astype(np.int64),
                "SALARY",
                pl.Series(["PAYROLL"] * employees.size, dtype=pl.String),
            )
        )

    # Bills on fixed days of the month.
    bill_weights = utc_hour_weights(day_start, tz, BILL_HOURS)
    for kind, due, text in BILLS:
        if not _paid_today(weekday, dom, due):
            continue
        payee_of = {"RENT": pop.landlord, "UTILITY": pop.utility, "PHONE": pop.phone}[kind]
        cents_of = {"RENT": pop.rent_cents, "UTILITY": pop.utility_cents, "PHONE": pop.phone_cents}[
            kind
        ]
        payers = np.flatnonzero(retail & (payee_of >= 0))
        jitter = 1 + rng.normal(0, 0.1 if kind == "UTILITY" else 0.0, payers.size)
        frames.append(
            _frame(
                _times(rng, day_ms, bill_weights, payers.size),
                payers,
                payee_of[payers],
                np.maximum(100, np.rint(cents_of[payers] * jitter)).astype(np.int64),
                kind,
                pl.Series([text] * payers.size, dtype=pl.String),
            )
        )

    diurnal = utc_hour_weights(day_start, tz, DIURNAL)
    new_per_day = config.behaviour.new_payee_rate_per_month / DAYS_PER_MONTH

    # Retail discretionary: person-to-person and purchases, plus rare large one-offs.
    bills_per_day = (
        (pop.landlord >= 0).astype(float) + (pop.utility >= 0) + (pop.phone >= 0)
    ) / DAYS_PER_MONTH
    retail_rate = np.maximum(0.0, config.behaviour.retail_payments_per_day_mean - bills_per_day)
    p_new = np.minimum(1.0, new_per_day / np.maximum(retail_rate, 1e-9))
    senders = np.flatnonzero(retail)
    payer = np.repeat(senders, rng.poisson(retail_rate[senders] * RETAIL_WEEKLY[weekday]))
    p2p = rng.random(payer.size) < P2P_SHARE
    payee = np.empty(payer.size, dtype=np.int64)
    payee[p2p] = _pick_payees(rng, payer[p2p], pop.friends, pop.friend_count, state.friends, p_new)
    payee[~p2p] = _pick_payees(
        rng, payer[~p2p], pop.merchants, pop.merchant_count, state.merchants, p_new
    )
    amount = np.where(
        p2p,
        _lognormal_cents(rng, pop.p2p_mu[payer], pop.p2p_sigma[payer]),
        _lognormal_cents(rng, pop.purchase_mu[payer], pop.purchase_sigma[payer]),
    )
    one_off = rng.random(payer.size) < ONE_OFF_SHARE
    amount[one_off] = _lognormal_cents(
        rng, np.full(int(one_off.sum()), np.log(300_000)), np.ones(int(one_off.sum()))
    )
    kinds = np.where(one_off, "ONE_OFF", np.where(p2p, "P2P", "PURCHASE"))
    remit = pl.Series(
        np.where(
            kinds == "PURCHASE",
            np.char.add(
                "ORDER ", np.char.zfill(rng.integers(0, 1_000_000, payer.size).astype(str), 6)
            ),
            np.where(
                kinds == "P2P",
                np.array(P2P_REMITTANCE, dtype=object)[
                    rng.integers(0, len(P2P_REMITTANCE), payer.size)
                ],
                np.array(ONE_OFF_REMITTANCE, dtype=object)[
                    rng.integers(0, len(ONE_OFF_REMITTANCE), payer.size)
                ],
            ),
        ).tolist(),  # object array (text and None) -> list, which polars can type as String
        dtype=pl.String,
    )
    times = _times(rng, day_ms, diurnal, payer.size)
    discretionary = pl.DataFrame(
        {
            "event_ms": times,
            "payer": payer,
            "payee": payee,
            "amount_cents": amount,
            "payment_type": kinds.astype(str),
            "remit": remit,
        },
        schema=EVENT_SCHEMA,
    )
    frames.append(discretionary)

    # Business suppliers: whatever the daily mean leaves after this business's payroll.
    payroll_per_day = np.bincount(
        pop.employer[~pop.is_business],
        weights=np.where(pop.pay_cycle_days[~pop.is_business] == 14, 1 / 14, 1 / DAYS_PER_MONTH),
        minlength=pop.n,
    )
    business_rate = np.maximum(
        0.0, config.behaviour.business_payments_per_day_mean - payroll_per_day
    )
    p_new_b = np.minimum(1.0, new_per_day / np.maximum(business_rate, 1e-9))
    firms = np.flatnonzero(open_now & pop.is_business)
    payer = np.repeat(firms, rng.poisson(business_rate[firms] * BUSINESS_WEEKLY[weekday]))
    payee = _pick_payees(rng, payer, pop.suppliers, pop.supplier_count, state.suppliers, p_new_b)
    frames.append(
        _frame(
            _times(rng, day_ms, diurnal, payer.size),
            payer,
            payee,
            _lognormal_cents(rng, pop.supplier_mu[payer], pop.supplier_sigma[payer]),
            "SUPPLIER",
            pl.Series(
                np.char.add(
                    "INVOICE ", np.char.zfill(rng.integers(0, 100_000, payer.size).astype(str), 5)
                ),
                dtype=pl.String,
            ),
        )
    )
    return pl.concat(frames)
