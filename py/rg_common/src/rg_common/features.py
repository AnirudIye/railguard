"""Loaders for the feature spec (contracts/features/features.vN.yaml, spec 8.1) and the reason-code
table (reason-codes.v1.yaml, spec 9.5)."""

from dataclasses import dataclass
from functools import cache
from typing import Any

import yaml

from rg_common.contracts import CONTRACTS_DIR


@dataclass(frozen=True)
class FeatureDef:
    name: str
    index: int
    dtype: str
    entity: str
    window: str | None
    definition: str
    missing_value: float | None
    expected_direction: str
    reason_code: str | None  # decision.v1 reason this feature raises when unusual
    null_rate_max: float  # DATA-001: the most rows that may be null
    sentinel_rate: tuple[float, float] | None  # DATA-001: the range of rows at missing_value
    cap: float | None = None  # v2+: the model sees min(v1 value, cap)


@dataclass(frozen=True)
class FeatureSpec:
    version: str
    timezone: str
    windows_ms: dict[str, int]
    remit_keywords: frozenset[str]
    features: tuple[FeatureDef, ...]

    @property
    def names(self) -> list[str]:
        return [f.name for f in self.features]

    @property
    def caps(self) -> dict[str, float]:
        """The features this version caps, by name; a vector of this version is the v1 vector
        with min(value, cap) applied to each."""
        return {f.name: f.cap for f in self.features if f.cap is not None}


def load_feature_spec(version: str = "v1") -> FeatureSpec:
    raw: dict[str, Any] = yaml.safe_load(
        (CONTRACTS_DIR / "features" / f"features.{version}.yaml").read_text()
    )
    features = tuple(
        FeatureDef(
            **f
            | {
                "sentinel_rate": tuple(f["sentinel_rate"]) if f["sentinel_rate"] else None,
                "cap": float(f["cap"]) if f.get("cap") is not None else None,
            }
        )
        for f in sorted(raw["features"], key=lambda f: f["index"])
    )
    if [f.index for f in features] != list(range(len(features))):
        raise ValueError(f"features.{version}.yaml indexes must be 0..n-1 with no gaps")
    return FeatureSpec(
        version=raw["version"],
        timezone=raw["timezone"],
        windows_ms={str(k): int(v) for k, v in raw["windows_ms"].items()},
        remit_keywords=frozenset(raw["remit_keywords"]),
        features=features,
    )


@dataclass(frozen=True)
class ReasonRule:
    """What one feature's value may be called; the table's own comments define each field."""

    above: str | None = None
    below: str | None = None
    missing: str | None = None
    at_least: float | None = None
    at_most: float | None = None

    def code(self, value: float, median: float, missing_value: float | None) -> str | None:
        """The code that is true of value, if any."""
        if missing_value is not None and value == missing_value:
            return self.missing
        if value > median and (self.at_least is None or value >= self.at_least):
            return self.above
        if value < median and (self.at_most is None or value <= self.at_most):
            return self.below
        return None


@cache
def load_reason_codes() -> dict[str, ReasonRule]:
    """The reason-code table, by feature name; a feature it doesn't list has no code."""
    raw = yaml.safe_load((CONTRACTS_DIR / "features" / "reason-codes.v1.yaml").read_text())
    return {name: ReasonRule(**rule) for name, rule in raw["features"].items()}
