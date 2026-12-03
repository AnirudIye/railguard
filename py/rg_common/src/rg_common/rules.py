"""The rule set (contracts/rules/rules.v1.yaml, spec 9.6, plan D4). The Java scorer parses the same
file with the same grammar; contracts/samples/rules_cases.jsonl keeps the two in step.

A rule fires when every condition holds. A condition whose input isn't available (a feature, or
the inflow share, when no features are given; the share when there was no inflow) doesn't hold.
"""

import math
import operator
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from rg_common.contracts import CONTRACTS_DIR
from rg_common.features import load_feature_spec

RULES_FILE = CONTRACTS_DIR / "rules" / "rules.v1.yaml"
COMPARATORS: dict[str, Callable[[Any, Any], bool]] = {
    "eq": operator.eq,
    "lt": operator.lt,
    "lte": operator.le,
    "gt": operator.gt,
    "gte": operator.ge,
}
MODES = ("MODEL", "RULES_ONLY")
ROLES = ("skeleton", "fraud", "fail_safe")
OUTCOMES = ("ALLOW", "HOLD", "BLOCK")
SHARE = "amount_share_of_inflow_1h"
RULE_KEYS = {"id", "role", "outcome", "code", "when"}
SHARE_TOLERANCE = 1e-9  # Java's Condition.SHARE_TOLERANCE; see rules.v1.yaml


@dataclass(frozen=True)
class Condition:
    input: str
    op: str
    value: float | str

    def holds(self, amount_cents: int, mode: str, features: Mapping[str, float] | None) -> bool:
        actual = _value(self.input, amount_cents, mode, features)
        if actual is None:
            return False
        if self.input == SHARE:
            return _within(self.op, float(actual), float(self.value))
        return COMPARATORS[self.op](actual, self.value)


def _within(op: str, actual: float, value: float) -> bool:
    """A comparison where anything within SHARE_TOLERANCE of the threshold counts as on it."""
    slack = SHARE_TOLERANCE * abs(value)
    return {
        "eq": abs(actual - value) <= slack,
        "lt": actual < value - slack,
        "lte": actual <= value + slack,
        "gt": actual > value + slack,
        "gte": actual >= value - slack,
    }[op]


@dataclass(frozen=True)
class Rule:
    id: str
    role: str
    outcome: str
    code: str
    when: tuple[Condition, ...]


def _value(
    name: str, amount_cents: int, mode: str, features: Mapping[str, float] | None
) -> float | str | None:
    if name == "amount_cents":
        return amount_cents
    if name == "mode":
        return mode
    if features is None:
        return None
    if name == SHARE:
        inflow_dollars = math.expm1(features["dbt_in_sum_log_1h"])
        return amount_cents / (inflow_dollars * 100) if inflow_dollars > 0 else None
    return features[name]


def _condition(raw: Any, inputs: set[str]) -> Condition:
    if not isinstance(raw, dict) or "input" not in raw:
        raise ValueError(f"a condition needs an input: {raw!r}")
    ops = [k for k in raw if k != "input"]
    if len(ops) != 1 or ops[0] not in COMPARATORS:
        raise ValueError(f"a condition needs exactly one of {sorted(COMPARATORS)}: {raw!r}")
    name, op, value = raw["input"], ops[0], raw[ops[0]]
    if name not in inputs:
        raise ValueError(f"unknown rule input {name!r}")
    if name == "mode":
        if op != "eq" or value not in MODES:
            raise ValueError(f"mode only takes eq with one of {MODES}: {raw!r}")
    elif isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} needs a number: {raw!r}")
    return Condition(name, op, value)


def _rule(raw: Any, inputs: set[str]) -> Rule:
    if not isinstance(raw, dict) or set(raw) != RULE_KEYS:
        raise ValueError(f"a rule has exactly the keys {sorted(RULE_KEYS)}: {raw!r}")
    if raw["role"] not in ROLES or raw["outcome"] not in OUTCOMES:
        raise ValueError(f"bad role or outcome in rule {raw['id']}")
    if not isinstance(raw["when"], list) or not raw["when"]:
        raise ValueError(f"rule {raw['id']} needs at least one condition")
    when = tuple(_condition(c, inputs) for c in raw["when"])
    return Rule(str(raw["id"]), raw["role"], raw["outcome"], str(raw["code"]), when)


def load_rules(path: Path = RULES_FILE) -> list[Rule]:
    """Parse a rules file strictly; raises ValueError if anything is unknown or missing."""
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict) or set(raw) != {"version", "rules"}:
        raise ValueError("a rules file has exactly the keys version and rules")
    inputs = {"amount_cents", "mode", SHARE, *load_feature_spec().names}
    return [_rule(r, inputs) for r in raw["rules"]]


def evaluate(
    rules: Sequence[Rule],
    *,
    amount_cents: int,
    mode: str,
    features: Mapping[str, float] | None,
) -> list[Rule]:
    """The rules that fire, in file order."""
    return [r for r in rules if all(c.holds(amount_cents, mode, features) for c in r.when)]


def fraud_rules(rules: Sequence[Rule]) -> list[Rule]:
    """The fraud rules (R001-R004), the rules-only baseline."""
    return [r for r in rules if r.role == "fraud"]


def amount_threshold(rules: Sequence[Rule], rule_id: str) -> int:
    """The amount_cents a rule's amount condition compares against (R001's is what structuring
    hides under)."""
    rule = next(r for r in rules if r.id == rule_id)
    return int(next(c.value for c in rule.when if c.input == "amount_cents"))
