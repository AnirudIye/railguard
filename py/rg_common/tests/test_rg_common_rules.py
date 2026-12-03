"""The shared rule grammar (plan D4) against the parity table the Java scorer also runs."""

import json
from pathlib import Path
from typing import Any

import pytest

from rg_common.contracts import CONTRACTS_DIR
from rg_common.rules import amount_threshold, evaluate, fraud_rules, load_rules

CASES: list[dict[str, Any]] = [
    json.loads(line)
    for line in (CONTRACTS_DIR / "samples" / "rules_cases.jsonl").read_text().splitlines()
]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shipped_rules_match_the_parity_table(case: dict[str, Any]) -> None:
    fired = evaluate(
        load_rules(),
        amount_cents=case["amount_cents"],
        mode=case["mode"],
        features=case["features"],
    )
    assert [r.id for r in fired] == case["fired"]


def test_without_features_only_r005_can_fire() -> None:
    rules = load_rules()
    fired = {
        r.id
        for cents in (1, 99_999, 100_000, 300_000, 500_000, 1_000_000, 10**9)
        for mode in ("MODEL", "RULES_ONLY")
        for r in evaluate(rules, amount_cents=cents, mode=mode, features=None)
    }
    assert fired == {"R005"}  # R000, the M1 skeleton rule, is retired (M4)


def test_fraud_rules_are_r001_to_r004() -> None:
    assert [r.id for r in fraud_rules(load_rules())] == ["R001", "R002", "R003", "R004"]


def test_r001_amount_threshold_comes_from_the_file() -> None:
    assert amount_threshold(load_rules(), "R001") == 500_000


GOOD = "{input: amount_cents, gte: 1000000}"
MALFORMED = {
    "two comparators": "{input: amount_cents, gte: 1, lte: 5}",
    "no comparator": "{input: amount_cents}",
    "unknown comparator": "{input: amount_cents, ge: 1}",
    "unknown input": "{input: dbt_shoe_size, gte: 1}",
    "mode with an order comparator": "{input: mode, gte: MODEL}",
    "unknown mode": "{input: mode, eq: SHADOW}",
    "string threshold": "{input: amount_cents, gte: '5000'}",
    "boolean threshold": "{input: dbt_new_payee, eq: true}",
}


def _rules_file(tmp_path: Path, condition: str, extra: str = "") -> Path:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "version: v1\nrules:\n  - id: R900\n    role: skeleton\n    outcome: HOLD\n"
        f"    code: AMOUNT_HIGH\n{extra}    when:\n      - {condition}\n"
    )
    return path


def test_a_well_formed_file_loads(tmp_path: Path) -> None:
    assert [r.id for r in load_rules(_rules_file(tmp_path, GOOD))] == ["R900"]


@pytest.mark.parametrize("condition", MALFORMED.values(), ids=MALFORMED.keys())
def test_malformed_conditions_are_rejected(tmp_path: Path, condition: str) -> None:
    with pytest.raises(ValueError):
        load_rules(_rules_file(tmp_path, condition))


def test_unknown_rule_key_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        load_rules(_rules_file(tmp_path, GOOD, extra="    amount_cents_gte: 1\n"))


def test_rule_without_conditions_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "version: v1\nrules:\n  - {id: R900, role: skeleton, outcome: HOLD, code: X, when: []}\n"
    )
    with pytest.raises(ValueError):
        load_rules(path)
