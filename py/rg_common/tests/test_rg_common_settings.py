"""Settings build the database URL from the .env fields, or take an override (M5 plan, Task 1)."""

import pytest

from rg_common.settings import Settings


def _fresh() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


def test_settings_builds_the_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in {
        "POSTGRES_USER": "u",
        "POSTGRES_PASSWORD": "p",
        "POSTGRES_DB": "d",
        "S3_ACCESS_KEY": "a",
        "S3_SECRET_KEY": "s",
    }.items():
        monkeypatch.setenv(k, v)
    assert _fresh().database_url == "postgresql+psycopg://u:p@127.0.0.1:5432/d"
    monkeypatch.setenv("RG_DATABASE_URL", "postgresql+psycopg://x")
    assert _fresh().database_url == "postgresql+psycopg://x"
