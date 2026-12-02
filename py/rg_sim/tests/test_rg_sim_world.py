"""Normal behaviour, day buckets, balances and the streamed writer (spec 7.3, 7.4)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.behaviour import DAY_MS, _pick_payees
from rg_sim.config import SimConfig
from rg_sim.population import build_population
from rg_sim.world import DayBuckets, apply_day, build

START = datetime(2027, 1, 4, tzinfo=UTC)


def config(days: int, retail: int, business: int, new: int, seed: int = 21) -> SimConfig:
    raw = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
    raw.update({"seed": seed, "days": days})
    raw["accounts"].update({"retail": retail, "business": business, "new_accounts_per_day": new})
    raw["fraud"].update({"ato_monthly_prob": 0.0, "app_scam_monthly_prob": 0.0})
    return SimConfig.model_validate(raw)


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> tuple[SimConfig, pl.DataFrame]:
    cfg = config(days=40, retail=300, business=40, new=3)
    out = tmp_path_factory.mktemp("runs") / "world"
    build(cfg, out)
    payments = pl.read_parquet(out / "payments.parquet").with_columns(
        event_ms=pl.col("created_at")
        .str.to_datetime("%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="ms", time_zone="UTC")
        .dt.epoch("ms")
    )
    return cfg, payments


def _index(cfg: SimConfig) -> dict[str, int]:
    pop = build_population(cfg, np.random.default_rng(cfg.seed))
    return {account: i for i, account in enumerate(pop.account_id.tolist())}


def test_outgoing_rate_matches_config_mean(world: tuple[SimConfig, pl.DataFrame]) -> None:
    cfg, payments = world
    pop = build_population(cfg, np.random.default_rng(cfg.seed))
    idx = _index(cfg)
    payer = np.array([idx[a] for a in payments["debtor_account"].to_list()])
    for business, mean in (
        (False, cfg.behaviour.retail_payments_per_day_mean),
        (True, cfg.behaviour.business_payments_per_day_mean),
    ):
        open_account_days = sum(
            cfg.days - pop.open_day[a] for a in range(pop.n) if pop.is_business[a] == business
        )
        sent = int((pop.is_business[payer] == business).sum())
        assert sent / open_account_days == pytest.approx(mean, rel=0.10)


def test_salary_paid_on_business_days_by_the_employer(
    world: tuple[SimConfig, pl.DataFrame],
) -> None:
    cfg, payments = world
    pop = build_population(cfg, np.random.default_rng(cfg.seed))
    idx = _index(cfg)
    salaries = payments.filter(pl.col("gt_payment_type") == "SALARY")
    assert salaries.height > 0
    for row in salaries.iter_rows(named=True):
        employee = idx[row["creditor_account"]]
        assert idx[row["debtor_account"]] == pop.employer[employee]
        start_ms = int(START.timestamp() * 1000)
        day = START + timedelta(days=(row["event_ms"] - start_ms) // DAY_MS)
        assert day.weekday() < 5


@pytest.mark.parametrize(("kind", "due"), [("RENT", 1), ("UTILITY", 15), ("PHONE", 20)])
def test_bills_land_near_their_monthly_day(
    world: tuple[SimConfig, pl.DataFrame], kind: str, due: int
) -> None:
    _, payments = world
    bills = payments.filter(pl.col("gt_payment_type") == kind)
    assert bills.height > 0
    days_of_month = {int(created[8:10]) for created in bills["created_at"].to_list()}
    assert days_of_month <= {due, due + 1, due + 2}


def test_no_payment_before_either_party_opens(world: tuple[SimConfig, pl.DataFrame]) -> None:
    cfg, payments = world
    pop = build_population(cfg, np.random.default_rng(cfg.seed))
    idx = _index(cfg)
    day = (payments["event_ms"].to_numpy() - int(START.timestamp() * 1000)) // DAY_MS
    for column in ("debtor_account", "creditor_account"):
        opened = pop.open_day[[idx[a] for a in payments[column].to_list()]]
        assert (opened <= day).all(), column


def test_pick_payees_takes_new_payees_at_the_requested_rate() -> None:
    rng = np.random.default_rng(5)
    owners = 2_000
    pool = np.tile(np.arange(100, 120, dtype=np.int64), (owners, 1))
    known = np.full(owners, 3, dtype=np.int64)
    payer = np.repeat(np.arange(owners, dtype=np.int64), 10)
    payee = _pick_payees(rng, payer, pool, np.full(owners, 20), known, np.full(owners, 0.05))
    new_share = (known - 3).sum() / payer.size
    assert new_share == pytest.approx(0.05, rel=0.1)
    assert (payee >= 100).all() and (payee < 120).all()
    positions = payee - 100
    assert (positions < known[payer]).all()  # never beyond what the account now knows


def test_new_payee_rate_in_a_plausible_range(world: tuple[SimConfig, pl.DataFrame]) -> None:
    """Sanity only: first-time payees after day 20, for accounts open from day 0, land between
    the configured rate and twice it (the excess is known payees paid for the first time)."""
    cfg, payments = world
    pop = build_population(cfg, np.random.default_rng(cfg.seed))
    initial = set(pop.account_id[pop.open_day == 0].tolist())
    discretionary = payments.filter(
        pl.col("gt_payment_type").is_in(["P2P", "PURCHASE", "SUPPLIER"])
        & pl.col("debtor_account").is_in(initial)
    )
    first = discretionary.group_by("debtor_account", "creditor_account").agg(
        pl.col("event_ms").min()
    )
    start_ms = int(START.timestamp() * 1000)
    late = first.filter(pl.col("event_ms") >= start_ms + 20 * DAY_MS).height
    per_account_month = late / discretionary["debtor_account"].n_unique() / ((cfg.days - 20) / 30)
    rate = cfg.behaviour.new_payee_rate_per_month
    assert rate <= per_account_month <= 2 * rate


def test_weekend_purchases_busier_than_weekdays(world: tuple[SimConfig, pl.DataFrame]) -> None:
    _, payments = world
    purchases = payments.filter(pl.col("gt_payment_type") == "PURCHASE").with_columns(
        weekday=pl.col("created_at").str.slice(0, 10).str.to_date().dt.weekday()
    )
    per_day = purchases.group_by("weekday").len()
    weekend = per_day.filter(pl.col("weekday") >= 6)["len"].mean()
    weekday = per_day.filter(pl.col("weekday") <= 5)["len"].mean()
    assert weekend > weekday  # type: ignore[operator]


def test_apply_day_floors_balances_at_zero() -> None:
    balances = np.array([1_000, 50, 0], dtype=np.int64)
    after = apply_day(
        balances,
        payer=np.array([0, 1, 1]),
        payee=np.array([2, 2, 0]),
        amount_cents=np.array([300, 80, 10]),
    )
    assert after.tolist() == [710, 0, 380]
    assert balances.tolist() == [1_000, 50, 0]  # input untouched


def test_day_buckets_route_by_event_day_and_drop_outside_window() -> None:
    start_ms = int(START.timestamp() * 1000)
    buckets = DayBuckets(start_ms, days=3)
    buckets.add(
        pl.DataFrame(
            {"event_ms": [start_ms - 1, start_ms, start_ms + DAY_MS + 5, start_ms + 3 * DAY_MS]}
        )
    )
    assert buckets.pop(0)["event_ms"].to_list() == [start_ms]
    assert buckets.pop(1)["event_ms"].to_list() == [start_ms + DAY_MS + 5]
    assert buckets.pop(2).height == 0


def test_payments_parquet_has_payment_type_and_no_parts_left(tmp_path: Path) -> None:
    out = tmp_path / "w"
    build(config(days=2, retail=50, business=8, new=1), out)
    assert not (out / "parts").exists()
    assert "gt_payment_type" in pl.read_parquet_schema(out / "payments.parquet")


def test_a_rebuild_ignores_day_files_left_by_an_interrupted_run(tmp_path: Path) -> None:
    cfg = config(days=3, retail=60, business=6, new=1)
    out = tmp_path / "run"
    build(cfg, out)
    first = pl.read_parquet(out / "payments.parquet")
    (out / "parts").mkdir()
    first.write_parquet(out / "parts" / "day-999.parquet")  # left over from an earlier run
    build(cfg, out)
    assert pl.read_parquet(out / "payments.parquet").equals(first)
    assert not (out / "parts").exists()
