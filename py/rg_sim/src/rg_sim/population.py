"""The account population (spec 7.3, 6.3): who exists, when they open, and how they behave.

Indices: retail accounts first, then business accounts, then accounts opened during the run
(retail, new_accounts_per_day each day). Payee pools draw only from the initial population, so
every pool member is open from day 0. Every draw comes from the caller's seeded generator.
"""

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from rg_sim.config import SimConfig

Ints = npt.NDArray[np.int64]
Floats = npt.NDArray[np.float64]
Bools = npt.NDArray[np.bool_]
Strs = npt.NDArray[np.str_]

MAX_FRIENDS = 20
MAX_MERCHANTS = 15
MAX_SUPPLIERS = 15
ZIPF_EXPONENT = 1.1  # a few employers and merchants get most of the traffic


@dataclass(frozen=True)
class Population:
    account_id: Strs
    name: Strs
    institution: Ints
    is_business: Bools
    open_day: Ints  # 0-based sim day the account opens; 0 for the initial population
    employer: Ints  # business index paying this retail account's salary; -1 for businesses
    pay_cycle_days: Ints  # 14 (biweekly) or 30 (monthly); 0 for businesses
    pay_anchor: Ints  # biweekly: day offset 0-13; monthly: day of month (15 or 28)
    salary_cents: Ints
    landlord: Ints  # -1 when the account pays no rent
    utility: Ints
    phone: Ints
    rent_cents: Ints
    utility_cents: Ints
    phone_cents: Ints
    friends: Ints  # [n, MAX_FRIENDS] padded with -1; retail payees for P2P
    friend_count: Ints
    merchants: Ints  # [n, MAX_MERCHANTS]; businesses paid for purchases
    merchant_count: Ints
    suppliers: Ints  # [n, MAX_SUPPLIERS]; businesses a business pays
    supplier_count: Ints
    p2p_mu: Floats  # lognormal location (log cents) and spread per account
    p2p_sigma: Floats
    purchase_mu: Floats
    purchase_sigma: Floats
    supplier_mu: Floats
    supplier_sigma: Floats
    opening_balance_cents: Ints

    @property
    def n(self) -> int:
        return len(self.account_id)


def _zipf_weights(count: int) -> Floats:
    weights = 1.0 / np.arange(1, count + 1) ** ZIPF_EXPONENT
    return np.asarray(weights / weights.sum(), dtype=np.float64)


def _pools(
    rng: np.random.Generator,
    owners: int,
    candidates: Ints,
    low: int,
    high: int,
    width: int,
    weights: Floats | None,
    exclude_self: bool,
) -> tuple[Ints, Ints]:
    """For each owner, low..high payees drawn from candidates (padded with -1), in one draw.

    Drawn with replacement, so a payee can appear twice in a pool (it is then paid more often).
    candidates must be sorted; an owner drawn as its own payee is moved to the next candidate.
    """
    counts = rng.integers(low, high + 1, size=owners).astype(np.int64)
    picks = rng.choice(candidates, size=(owners, width), p=weights).astype(np.int64)
    if exclude_self:
        own = np.arange(owners)[:, None]
        following = candidates[(np.searchsorted(candidates, picks) + 1) % len(candidates)]
        picks = np.where(picks == own, following, picks)
    picks[np.arange(width)[None, :] >= counts[:, None]] = -1
    return picks, counts


def build_population(config: SimConfig, rng: np.random.Generator) -> Population:
    retail, business = config.accounts.retail, config.accounts.business
    initial = retail + business
    new = config.accounts.new_accounts_per_day * config.days
    n = initial + new

    institution = rng.choice(np.array(config.accounts.institutions, dtype=np.int64), size=n)
    is_business = np.zeros(n, dtype=np.bool_)
    is_business[retail:initial] = True
    open_day = np.zeros(n, dtype=np.int64)
    open_day[initial:] = np.repeat(
        np.arange(config.days, dtype=np.int64), config.accounts.new_accounts_per_day
    )
    number = np.arange(1, n + 1)
    account_id = np.array([f"CA-{i}-{a:012d}" for i, a in zip(institution, number, strict=True)])
    name = np.where(is_business, "SIM MERCHANT ", "SIM PERSON ").astype(object) + number.astype(str)

    businesses = np.arange(retail, initial, dtype=np.int64)
    popularity = _zipf_weights(business)
    rng.shuffle(popularity)  # which business is popular is random, not its index

    employer = np.full(n, -1, dtype=np.int64)
    retail_idx = np.flatnonzero(~is_business)
    employer[retail_idx] = rng.choice(businesses, size=len(retail_idx), p=popularity)
    pay_cycle = np.zeros(n, dtype=np.int64)
    pay_cycle[retail_idx] = np.where(rng.random(len(retail_idx)) < 0.6, 14, 30)
    pay_anchor = np.where(
        pay_cycle == 14, rng.integers(0, 14, size=n), np.where(rng.random(n) < 0.5, 15, 28)
    ).astype(np.int64)
    salary = np.where(
        pay_cycle == 14,
        rng.lognormal(np.log(200_000), 0.35, size=n),
        rng.lognormal(np.log(420_000), 0.35, size=n),
    )
    salary_cents = np.where(pay_cycle > 0, np.maximum(100, np.rint(salary)), 0).astype(np.int64)

    def bill(share: float, median_cents: float, sigma: float) -> tuple[Ints, Ints]:
        payee = np.full(n, -1, dtype=np.int64)
        pays = (~is_business) & (rng.random(n) < share)
        payee[pays] = rng.choice(businesses, size=int(pays.sum()), p=popularity)
        cents = np.where(
            pays, np.maximum(100, np.rint(rng.lognormal(np.log(median_cents), sigma, size=n))), 0
        )
        return payee, cents.astype(np.int64)

    landlord, rent_cents = bill(0.6, 160_000, 0.35)
    utility, utility_cents = bill(0.9, 12_000, 0.4)
    phone, phone_cents = bill(0.95, 7_000, 0.25)

    initial_retail = np.arange(retail, dtype=np.int64)
    friends, friend_count = _pools(rng, n, initial_retail, 3, MAX_FRIENDS, MAX_FRIENDS, None, True)
    merchants, merchant_count = _pools(
        rng, n, businesses, 5, MAX_MERCHANTS, MAX_MERCHANTS, popularity, False
    )
    suppliers, supplier_count = _pools(
        rng, n, businesses, 3, MAX_SUPPLIERS, MAX_SUPPLIERS, popularity, True
    )
    no_suppliers = ~is_business
    suppliers[no_suppliers] = -1
    supplier_count[no_suppliers] = 0

    balance = np.where(
        is_business,
        rng.lognormal(np.log(5_000_000), 1.0, size=n),
        rng.lognormal(np.log(300_000), 1.0, size=n),
    )
    return Population(
        account_id=account_id,
        name=name.astype(str),
        institution=institution,
        is_business=is_business,
        open_day=open_day,
        employer=employer,
        pay_cycle_days=pay_cycle,
        pay_anchor=pay_anchor,
        salary_cents=salary_cents,
        landlord=landlord,
        utility=utility,
        phone=phone,
        rent_cents=rent_cents,
        utility_cents=utility_cents,
        phone_cents=phone_cents,
        friends=friends,
        friend_count=friend_count,
        merchants=merchants,
        merchant_count=merchant_count,
        suppliers=suppliers,
        supplier_count=supplier_count,
        p2p_mu=rng.normal(np.log(6_000), 0.5, size=n),
        p2p_sigma=rng.uniform(0.4, 0.9, size=n),
        purchase_mu=rng.normal(np.log(4_500), 0.5, size=n),
        purchase_sigma=rng.uniform(0.5, 1.0, size=n),
        supplier_mu=rng.normal(np.log(250_000), 0.7, size=n),
        supplier_sigma=rng.uniform(0.3, 0.8, size=n),
        opening_balance_cents=np.maximum(100, np.rint(balance)).astype(np.int64),
    )
