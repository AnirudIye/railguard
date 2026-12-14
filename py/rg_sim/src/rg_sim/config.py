"""Simulator config (spec 7.2): the world's size, behaviour, fraud and drift settings."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FraudType = Literal["ATO", "APP_SCAM", "MULE", "STRUCTURING"]
FRAUD_TYPES: tuple[FraudType, ...] = ("ATO", "APP_SCAM", "MULE", "STRUCTURING")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Accounts(_Strict):
    retail: int = Field(ge=2)
    business: int = Field(ge=2)
    institutions: list[int] = Field(min_length=2)
    new_accounts_per_day: int = Field(ge=0)

    @field_validator("institutions")
    @classmethod
    def _fictional_only(cls, value: list[int]) -> list[int]:
        if any(not 901 <= i <= 915 for i in value):
            raise ValueError("institutions must be the fictional numbers 901-915 (spec 6.3)")
        return value


class Behaviour(_Strict):
    timezone_for_diurnal: str
    retail_payments_per_day_mean: float = Field(gt=0)
    business_payments_per_day_mean: float = Field(gt=0)
    new_payee_rate_per_month: float = Field(ge=0)


class Fraud(_Strict):
    ato_monthly_prob: float = Field(ge=0, le=1)
    ato_max_drain_cents: int = Field(ge=100)  # one takeover never drains more than this
    app_scam_monthly_prob: float = Field(ge=0, le=1)
    mule_rings: int = Field(ge=1)
    mule_ring_size: tuple[int, int]
    report_prob: dict[FraudType, float]
    report_delay_days_median: dict[FraudType, float]
    report_delay_days_max: int = Field(ge=1)

    @model_validator(mode="after")
    def _complete(self) -> "Fraud":
        low, high = self.mule_ring_size
        if not 3 <= low <= high:
            raise ValueError("mule_ring_size must be [low, high] with 3 <= low <= high")
        for name, table in (
            ("report_prob", self.report_prob),
            ("report_delay_days_median", self.report_delay_days_median),
        ):
            if set(table) != set(FRAUD_TYPES):
                raise ValueError(f"{name} needs exactly the keys {FRAUD_TYPES}")
        if any(not 0 <= p <= 1 for p in self.report_prob.values()):
            raise ValueError("report_prob values must be probabilities")
        if any(d <= 0 for d in self.report_delay_days_median.values()):
            raise ValueError("report delays must be positive")
        return self


class Drift(_Strict):
    enabled: bool
    start_day: int = Field(ge=1)
    scenario: Literal["structuring"]
    # Batches of old mule proceeds sent through the structuring rings each day (Poisson mean, M8
    # A1). Left out of config.json at 0, so worlds that don't set it keep their config hash.
    extra_proceeds_per_day: float = Field(default=0.0, ge=0, exclude_if=lambda v: v == 0)


class SimConfig(_Strict):
    seed: int
    start: datetime
    days: int = Field(ge=1)
    accounts: Accounts
    behaviour: Behaviour
    fraud: Fraud
    drift: Drift

    @field_validator("start")
    @classmethod
    def _utc_midnight(cls, value: datetime) -> datetime:
        if value.utcoffset() is None or value.utcoffset() != UTC.utcoffset(None):
            raise ValueError("start must be a UTC timestamp")
        if (value.hour, value.minute, value.second, value.microsecond) != (0, 0, 0, 0):
            raise ValueError("start must be midnight UTC")
        return value


def load_config(path: Path) -> SimConfig:
    return SimConfig.model_validate(yaml.safe_load(path.read_text()))
