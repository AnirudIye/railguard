"""Simulator config (spec 7.2). M1 carries only what the minimal retail world needs."""

from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Accounts(_Strict):
    retail: int = Field(ge=2)
    institutions: list[int] = Field(min_length=1)

    @field_validator("institutions")
    @classmethod
    def _fictional_only(cls, value: list[int]) -> list[int]:
        if any(not 901 <= i <= 915 for i in value):
            raise ValueError("institutions must be the fictional numbers 901-915 (spec 6.3)")
        return value


class Behaviour(_Strict):
    timezone_for_diurnal: str
    retail_payments_per_day_mean: float = Field(gt=0)


class SimConfig(_Strict):
    seed: int
    start: datetime
    days: int = Field(ge=1)
    accounts: Accounts
    behaviour: Behaviour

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
