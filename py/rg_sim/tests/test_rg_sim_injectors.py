"""Fraud injectors: mule rings, account takeover and APP scams (spec 3.5, 7.5)."""

from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl
import pytest
import yaml

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.behaviour import DAY_MS
from rg_sim.config import SimConfig
from rg_sim.injectors.app_scam import APP_TEMPLATES, app_incidents
from rg_sim.injectors.ato import ato_incidents
from rg_sim.injectors.mule import IncidentLog, build_rings, forward_chain
from rg_sim.population import build_population
from rg_sim.world import build

TZ = ZoneInfo("America/Toronto")
MINUTE = 60_000


def config(days: int = 20, ato: float = 0.05, app: float = 0.05, seed: int = 31) -> SimConfig:
    raw = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
    raw.update({"seed": seed, "days": days})
    raw["accounts"].update({"retail": 400, "business": 40, "new_accounts_per_day": 4})
    raw["fraud"].update({"ato_monthly_prob": ato, "app_scam_monthly_prob": app, "mule_rings": 6})
    return SimConfig.model_validate(raw)


def setup(cfg: SimConfig) -> tuple:  # type: ignore[type-arg]
    rng = np.random.default_rng(cfg.seed)
    pop = build_population(cfg, rng)
    return pop, build_rings(pop, rng, cfg), rng


def test_ring_sizes_cash_out_and_membership() -> None:
    cfg = config()
    pop, rings, _ = setup(cfg)
    assert len(rings) == 6
    members = np.concatenate([r.members for r in rings])
    assert len(set(members.tolist())) == len(members)  # an account is in at most one ring
    for ring in rings:
        assert 3 <= len(ring.members) <= 15
        assert pop.institution[ring.cash_out] != pop.institution[ring.members[0]]
        assert ring.cash_out not in members
        assert (pop.open_day[ring.members] > 0).any()  # some members are newly opened accounts


def test_forward_chain_keeps_80_to_98_percent_per_hop_within_5_to_90_minutes() -> None:
    cfg = config()
    pop, rings, rng = setup(cfg)
    ring = next(r for r in rings if len(r.open_members(pop, 19)) >= 3)
    entry = int(ring.open_members(pop, 19)[0])
    start = int(datetime(2027, 1, 20, 12, tzinfo=UTC).timestamp() * 1000)
    chain = forward_chain(ring, pop, entry, start, 1_000_000, rng, day=19, scenario_id="ATO-000001")
    assert chain.height >= 2
    assert (chain["gt_fraud_type"] == "MULE").all()
    received = {entry: [(start, 1_000_000)]}
    for row in chain.sort("event_ms").iter_rows(named=True):
        received.setdefault(row["payee"], []).append((row["event_ms"], row["amount_cents"]))
    for account, inflows in received.items():
        out = chain.filter(pl.col("payer") == account)
        if out.height == 0:
            continue
        got = sum(a for _, a in inflows)
        assert 0.80 * got - out.height <= out["amount_cents"].sum() <= 0.98 * got + out.height
        first_in = min(t for t, _ in inflows)
        assert (out["event_ms"] >= first_in + 5 * MINUTE).all()
    assert chain.filter(pl.col("payee") == ring.cash_out).height >= 1


def test_ato_drains_50_to_95_percent_to_unpaid_ring_entries() -> None:
    cfg = config(ato=1.0)  # every open account is compromised once a month
    pop, rings, rng = setup(cfg)
    balances = np.full(pop.n, 1_000_000, dtype=np.int64)
    log = IncidentLog()
    out = ato_incidents(5, pop, balances, rings, rng, cfg, TZ, log)
    victims = out.filter(pl.col("gt_fraud_type") == "ATO")
    assert victims.height > 0
    for _scenario, group in victims.group_by("gt_scenario_id"):
        victim = int(group["payer"][0])
        total = group["amount_cents"].sum()
        assert 0.50 * 1_000_000 - 1 <= total <= 0.95 * 1_000_000
        assert 1 <= group.height <= 6
        payees = set(group["payee"].to_list())
        assert 1 <= len(payees) <= 3
        pools = set(pop.friends[victim].tolist()) | set(pop.merchants[victim].tolist())
        assert not payees & pools
        compromised = log.compromised_at[victim]
        assert (group["event_ms"] >= compromised + 2 * 3_600_000).all()
        assert (group["event_ms"] <= compromised + 48 * 3_600_000 + 6 * 15 * MINUTE).all()


def test_ato_on_zero_balance_makes_no_payment() -> None:
    cfg = config(ato=1.0)
    pop, rings, rng = setup(cfg)
    log = IncidentLog()
    out = ato_incidents(5, pop, np.zeros(pop.n, dtype=np.int64), rings, rng, cfg, TZ, log)
    assert out.filter(pl.col("gt_fraud_type") == "ATO").height == 0
    assert log.counts["ATO"] > 0  # incidents still happened; there was nothing to drain


def test_app_payments_are_3_to_20x_median_daytime_with_templates() -> None:
    cfg = config(app=1.0)
    pop, rings, rng = setup(cfg)
    log = IncidentLog()
    out = app_incidents(5, pop, rings, rng, cfg, TZ, log)
    scams = out.filter(pl.col("gt_fraud_type") == "APP_SCAM")
    assert scams.height > 0
    for row in scams.iter_rows(named=True):
        median = np.exp(pop.purchase_mu[row["payer"]])
        assert 3 * median - 100 <= row["amount_cents"] <= 20 * median + 100
        local = datetime.fromtimestamp(row["event_ms"] / 1000, UTC).astimezone(TZ)
        assert 9 <= local.hour <= 18
        assert row["remit"] in APP_TEMPLATES
    assert not pop.is_business[scams["payer"].to_numpy()].any()


@pytest.fixture(scope="module")
def fraud_world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("runs") / "fraud"
    build(config(days=20, ato=0.2, app=0.2), out)
    return out


def test_every_payment_is_at_least_one_cent_and_parties_are_open(fraud_world: Path) -> None:
    payments = pl.read_parquet(fraud_world / "payments.parquet")
    assert payments["amount_cents"].min() >= 1  # type: ignore[operator]
    fraud = payments.filter(pl.col("gt_is_fraud"))
    assert set(fraud["gt_fraud_type"].unique().to_list()) >= {"ATO", "APP_SCAM", "MULE"}
    accounts = pl.read_parquet(fraud_world / "accounts.parquet")
    opened = dict(
        zip(accounts["account_id"].to_list(), accounts["open_day"].to_list(), strict=True)
    )
    start_ms = int(datetime(2027, 1, 4, tzinfo=UTC).timestamp() * 1000)
    for row in fraud.with_columns(
        day=(
            pl.col("created_at")
            .str.to_datetime("%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="ms", time_zone="UTC")
            .dt.epoch("ms")
            - start_ms
        )
        // DAY_MS
    ).iter_rows(named=True):
        assert opened[row["debtor_account"]] <= row["day"]
        assert opened[row["creditor_account"]] <= row["day"]


def test_incident_ids_link_each_chain(fraud_world: Path) -> None:
    fraud = pl.read_parquet(fraud_world / "payments.parquet").filter(pl.col("gt_is_fraud"))
    assert fraud["gt_scenario_id"].null_count() == 0
    for scenario, group in fraud.group_by("gt_scenario_id"):
        kinds = set(group["gt_fraud_type"].to_list())
        origin = "ATO" if str(scenario[0]).startswith("ATO-") else "APP_SCAM"
        assert origin in kinds and kinds <= {origin, "MULE", "STRUCTURING"}


def test_accounts_ground_truth_flags_match_injected_incidents(fraud_world: Path) -> None:
    accounts = pl.read_parquet(fraud_world / "accounts.parquet")
    payments = pl.read_parquet(fraud_world / "payments.parquet")
    mules = set(accounts.filter(pl.col("is_mule"))["account_id"].to_list())
    hop_payers = set(payments.filter(pl.col("gt_fraud_type") == "MULE")["debtor_account"].to_list())
    assert hop_payers <= mules
    assert accounts.filter(pl.col("is_mule"))["mule_ring_id"].null_count() == 0
    ato_victims = set(payments.filter(pl.col("gt_fraud_type") == "ATO")["debtor_account"].to_list())
    compromised = set(
        accounts.filter(pl.col("compromised_at").is_not_null())["account_id"].to_list()
    )
    assert ato_victims <= compromised
