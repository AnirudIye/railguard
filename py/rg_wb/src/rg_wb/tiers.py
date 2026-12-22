"""Risk tiers and what each requires (spec 10.5)."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from rg_common.inventory import Level

_TIERS = {
    (Level.HIGH, Level.HIGH): 1,
    (Level.HIGH, Level.MEDIUM): 1,
    (Level.HIGH, Level.LOW): 2,
    (Level.MEDIUM, Level.HIGH): 1,
    (Level.MEDIUM, Level.MEDIUM): 2,
    (Level.MEDIUM, Level.LOW): 3,
    (Level.LOW, Level.HIGH): 2,
    (Level.LOW, Level.MEDIUM): 3,
    (Level.LOW, Level.LOW): 3,
}


def tier_for(materiality: Level, complexity: Level) -> int:
    return _TIERS[materiality, complexity]


@dataclass(frozen=True)
class TierRules:
    families: frozenset[str] | None  # test-ID prefixes that run; None means every family
    extra_tests: frozenset[str]  # single tests that run on top of `families`
    shadow_days: int
    revalidate_days: int
    monitoring: str


# Every family in the spec 10.6 catalogue; Tier 2 is "all except ROB and OPS".
_FAMILIES = frozenset({"CAL", "DATA", "DOC", "EXPL", "FAIR", "OPS", "PAR", "PERF", "ROB", "STAB"})

TIER_RULES: Mapping[int, TierRules] = MappingProxyType(
    {
        1: TierRules(None, frozenset(), 3, 90, "daily"),
        2: TierRules(_FAMILIES - {"ROB", "OPS"}, frozenset(), 1, 180, "weekly"),
        3: TierRules(
            frozenset({"DATA"}), frozenset({"PERF-001", "CAL-001", "PAR-001"}), 0, 365, "monthly"
        ),
    }
)


def required(test_id: str, tier: int) -> bool:
    rules = TIER_RULES[tier]
    return (
        rules.families is None
        or test_id.split("-")[0] in rules.families
        or test_id in rules.extra_tests
    )
