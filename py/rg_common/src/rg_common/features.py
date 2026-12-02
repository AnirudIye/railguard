"""Loader for the feature spec (contracts/features/features.vN.yaml, spec 8.1)."""

from dataclasses import dataclass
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


def load_feature_spec(version: str = "v1") -> FeatureSpec:
    raw: dict[str, Any] = yaml.safe_load(
        (CONTRACTS_DIR / "features" / f"features.{version}.yaml").read_text()
    )
    features = tuple(FeatureDef(**f) for f in sorted(raw["features"], key=lambda f: f["index"]))
    if [f.index for f in features] != list(range(len(features))):
        raise ValueError(f"features.{version}.yaml indexes must be 0..n-1 with no gaps")
    return FeatureSpec(
        version=raw["version"],
        timezone=raw["timezone"],
        windows_ms={str(k): int(v) for k, v in raw["windows_ms"].items()},
        remit_keywords=frozenset(raw["remit_keywords"]),
        features=features,
    )
