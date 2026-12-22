"""Settings read from the environment and .env (the same names compose uses)."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    rg_database_url: str | None = None  # overrides the URL built from the fields above

    s3_endpoint: str = "http://127.0.0.1:8333"
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str = "railguard"

    rg_kafka_bootstrap: str = "127.0.0.1:9094"  # the host listener, as rg-sim uses

    rg_identity: str | None = None
    rg_developer_identity: str = "anirud.dev"
    rg_validator_identity: str = "anirud.validator"

    rg_runs_dir: Path = Path("data/runs")
    rg_reports_dir: Path = Path("reports")
    rg_scorer_cmd: str = "java -jar java/scorer/build/libs/scorer.jar"
    rg_publisher: bool = False  # registry-api also publishes lifecycle events

    @property
    def database_url(self) -> str:
        if self.rg_database_url:
            return self.rg_database_url
        return URL.create(
            "postgresql+psycopg", self.postgres_user, self.postgres_password,
            self.postgres_host, self.postgres_port, self.postgres_db,
        ).render_as_string(hide_password=False)  # fmt: skip
