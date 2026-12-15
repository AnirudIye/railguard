"""Config v2 (spec 7.2) and the account population (spec 7.3, 6.3)."""

from pathlib import Path

import numpy as np
import pydantic
import pytest
import yaml

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.config import SimConfig, load_config
from rg_sim.population import build_population

CONFIGS = CONTRACTS_DIR.parent / "sim" / "configs"


def small(**overrides: object) -> SimConfig:
    raw = yaml.safe_load((CONFIGS / "dev.yaml").read_text())
    raw["accounts"].update({"retail": 300, "business": 40, "new_accounts_per_day": 3})
    raw["days"] = 10
    raw.update(overrides)
    return SimConfig.model_validate(raw)


def test_full_config_matches_spec_values() -> None:
    full = load_config(CONFIGS / "full.yaml")
    assert full.days == 130  # M8 A4: extended from 120 for the drift story
    assert (full.accounts.retail, full.accounts.business) == (90_000, 10_000)
    assert full.accounts.new_accounts_per_day == 40
    assert full.behaviour.business_payments_per_day_mean == 6.0
    assert full.fraud.mule_rings == 60
    assert full.fraud.mule_ring_size == (3, 15)
    assert full.fraud.report_prob["MULE"] == 0.5
    assert full.fraud.report_delay_days_median["APP_SCAM"] == 10
    assert (full.drift.enabled, full.drift.start_day, full.drift.scenario) == (
        True,
        100,
        "structuring",
    )
    assert full.drift.extra_proceeds_per_day == 16  # M8 A1


@pytest.mark.parametrize("name", ["dev.yaml", "e2e.yaml", "full.yaml"])
def test_shipped_configs_load(name: str) -> None:
    load_config(CONFIGS / name)


def test_config_rejects_unknown_keys_and_real_institutions() -> None:
    raw = yaml.safe_load((CONFIGS / "dev.yaml").read_text())
    with pytest.raises(pydantic.ValidationError):
        SimConfig.model_validate(raw | {"surprise": 1})
    raw["accounts"]["institutions"] = [1, 901]
    with pytest.raises(pydantic.ValidationError):
        SimConfig.model_validate(raw)


def test_population_sizes_and_open_days() -> None:
    config = small()
    pop = build_population(config, np.random.default_rng(1))
    initial = 300 + 40
    assert pop.n == initial + 3 * 10
    assert (pop.open_day[:initial] == 0).all()
    assert pop.is_business[300:initial].all() and not pop.is_business[:300].any()
    new_days = pop.open_day[initial:]
    assert (np.diff(new_days) >= 0).all()
    assert np.bincount(new_days).tolist() == [3] * 10


def test_every_retail_account_has_a_business_employer() -> None:
    pop = build_population(small(), np.random.default_rng(2))
    retail = ~pop.is_business
    assert pop.is_business[pop.employer[retail]].all()
    assert (pop.employer[pop.is_business] == -1).all()
    assert set(pop.pay_cycle_days[retail].tolist()) <= {14, 30}


def test_payee_pools_never_contain_self_or_wrong_types() -> None:
    pop = build_population(small(), np.random.default_rng(3))
    for a in range(pop.n):
        friends = pop.friends[a, : pop.friend_count[a]]
        merchants = pop.merchants[a, : pop.merchant_count[a]]
        suppliers = pop.suppliers[a, : pop.supplier_count[a]]
        assert a not in friends and a not in suppliers
        assert not pop.is_business[friends].any()
        assert pop.is_business[merchants].all() and pop.is_business[suppliers].all()
        assert (pop.open_day[np.concatenate([friends, merchants, suppliers])] == 0).all()


def test_account_ids_and_names_are_fictional() -> None:
    pop = build_population(small(), np.random.default_rng(4))
    for account_id, name, business in zip(pop.account_id, pop.name, pop.is_business, strict=True):
        assert __import__("re").fullmatch(r"CA-9(0[1-9]|1[0-5])-\d{12}", account_id)
        prefix = "SIM MERCHANT " if business else "SIM PERSON "
        assert name.startswith(prefix) and name[len(prefix) :].isdigit()
    assert len(set(pop.account_id.tolist())) == pop.n


def test_opening_balances_positive_integer_cents() -> None:
    pop = build_population(small(), np.random.default_rng(5))
    assert pop.opening_balance_cents.dtype == np.int64
    assert (pop.opening_balance_cents > 0).all()


def test_population_is_deterministic(tmp_path: Path) -> None:
    a = build_population(small(), np.random.default_rng(9))
    b = build_population(small(), np.random.default_rng(9))
    for field in ("account_id", "employer", "friends", "merchants", "opening_balance_cents"):
        assert np.array_equal(getattr(a, field), getattr(b, field)), field
