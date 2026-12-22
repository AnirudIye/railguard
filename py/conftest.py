"""Fixtures shared by every package's tests: the dev world (built once, synthetic data), a
Postgres template database, a mocked S3 and generated loans in Freddie Mac's file shape."""

import os
import time
import uuid
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import boto3
import numpy as np
import pytest
import yaml
from moto import mock_aws
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.config import testcontainers_config

from rg_common.contracts import CONTRACTS_DIR
from rg_common.inventory import Level, Model, make_engine
from rg_common.settings import Settings
from rg_credit.dataset import build_loans
from rg_credit.freddie import ORIGINATION_COLUMNS, PERFORMANCE_FILE_COLUMNS
from rg_credit.run import KINDS, train
from rg_sim.config import SimConfig, load_config
from rg_sim.world import build
from rg_train.run import run
from rg_wb.db import upgrade

POSTGRES_IMAGE = (
    "postgres:17.12@sha256:97fb53376be3e4fb1a8a61421daa69dcc3bf2fa39bda3259f5245f9a455af1a9"
)
COLIMA_SOCKET = Path.home() / ".colima" / "default" / "docker.sock"


@pytest.fixture(scope="session")
def dev_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("runs") / "dev"
    build(load_config(CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml"), out)
    return out


@pytest.fixture(scope="session")
def small_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    raw = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
    raw.update({"seed": 11, "days": 40})
    raw["accounts"].update({"retail": 1_350, "business": 150, "new_accounts_per_day": 3})
    raw["fraud"].update({"ato_monthly_prob": 0.05, "app_scam_monthly_prob": 0.05})
    out = tmp_path_factory.mktemp("runs") / "small"
    build(SimConfig.model_validate(raw), out)
    return out


@pytest.fixture(scope="session")
def pg_template() -> Iterator[str]:
    """A Postgres container with an empty `rg_template` database; yields its admin URL."""
    # The reaper image already pulled locally; the library's default tag is not.
    testcontainers_config.ryuk_image = "testcontainers/ryuk:0.14.0"
    with pytest.MonkeyPatch.context() as env:
        # Colima (the dev laptop) needs these; Docker Desktop and CI don't. Same as scorer's gradle.
        if COLIMA_SOCKET.exists() and "DOCKER_HOST" not in os.environ:
            env.setenv("DOCKER_HOST", f"unix://{COLIMA_SOCKET}")
            env.setenv("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", "/var/run/docker.sock")
        yield from _postgres()


def _postgres() -> Iterator[str]:
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as pg:
        url = pg.get_connection_url()
        with create_engine(url, isolation_level="AUTOCOMMIT").connect() as c:
            c.execute(text("CREATE DATABASE rg_template"))
        # upgrade() disposes its engine on exit; CREATE DATABASE ... TEMPLATE needs no connections.
        upgrade(make_url(url).set(database="rg_template").render_as_string(hide_password=False))
        yield url


@pytest.fixture
def db_url(pg_template: str) -> Iterator[str]:
    name = f"rg_{uuid.uuid4().hex}"
    admin = create_engine(pg_template, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE {name} TEMPLATE rg_template"))
    yield make_url(pg_template).set(database=name).render_as_string(hide_password=False)
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture
def s3() -> Iterator[Any]:
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="railguard")
        yield client


@pytest.fixture
def settings(db_url: str, small_run: Path, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_user="test",
        postgres_password="test",
        postgres_db="test",
        rg_database_url=db_url,
        s3_access_key="test",
        s3_secret_key="test",
        rg_runs_dir=small_run.parent,
        rg_reports_dir=tmp_path,
    )


@pytest.fixture
def no_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """For code that builds Settings() itself: the required fields from the environment, and an
    empty cwd so a developer's .env is never read (CI has none)."""
    monkeypatch.chdir(tmp_path)
    for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "S3_ACCESS_KEY",
                 "S3_SECRET_KEY"):  # fmt: skip
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("RG_DEVELOPER_IDENTITY", "anirud.dev")


@pytest.fixture
def session(db_url: str) -> Iterator[Session]:
    engine = make_engine(db_url)
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture
def race(session: Session) -> Callable[[Callable[[Session], Any]], Any]:
    """Calls `second` in a transaction of its own while the session's is still open, waits until it
    is blocked, then commits the session's. Returns what second returned, or raises its error."""

    def run(second: Callable[[Session], Any]) -> Any:
        def attempt() -> Any:
            with Session(session.get_bind()) as other, other.begin():
                return second(other)

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(attempt)
            deadline = time.monotonic() + 10
            blocked = text("SELECT count(*) FROM pg_locks WHERE NOT granted")
            while not (future.done() or session.scalar(blocked)):
                assert time.monotonic() < deadline, "second neither finished nor blocked"
                time.sleep(0.01)
            session.commit()
            return future.result(10)

    return run


@pytest.fixture
def registered(session: Session) -> Model:
    model = Model(
        name="fraud_gbm",
        purpose="test",
        owner="anirud.dev",
        materiality=Level.HIGH,
        complexity=Level.HIGH,
        risk_tier=1,
    )
    session.add(model)
    session.flush()
    return model


@pytest.fixture(scope="session")
def small_artifacts(small_run: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """artifacts/v1 from one small training run; read-only for tests, copy it to change it."""
    return run(
        small_run,
        70,
        seed=5,
        trials=2,
        artifacts_dir=tmp_path_factory.mktemp("artifacts"),
        developer="anirud.dev",
    )


GENERATED_LOAN = {
    "credit_score": "740", "first_time_buyer": "N", "mi_pct": "0", "units": "1", "occupancy": "P",
    "cltv": "80", "dti": "35", "upb": "200000", "ltv": "80", "rate": "6.5", "channel": "R",
    "amortization": "FRM", "state": "ZZ", "property_type": "SF", "postal_code": "00000",
    "purpose": "P", "term_months": "360", "borrowers": "1", "seller": "GENERATED",
}  # fmt: skip


def _month(first: str, offset: int) -> str:
    months = int(first[:4]) * 12 + int(first[4:]) - 1 + offset
    return f"{months // 12}{months % 12 + 1:02d}"


def _write_year(folder: Path, year: int, loans: list[dict[str, Any]]) -> Path:
    """sample_<year>.zip in Freddie Mac's shape, from generated loans. A loan is origination
    fields by name, plus `statuses` (one per month from `start` months after the first payment,
    0 unless given), `zero` (the zero
    balance code of the last report) and `ages` (loan age per report)."""
    orig, perf = [], []
    for n, loan in enumerate(loans):
        given = {k: v for k, v in loan.items() if k not in ("statuses", "zero", "ages", "start")}
        row = {"loan_id": f"F{year % 100:02d}Q1{n:07d}", "first_payment": f"{year}03"}
        row = GENERATED_LOAN | row | given
        orig.append("|".join(row.get(c, "") for c in ORIGINATION_COLUMNS))
        statuses = loan.get("statuses", ["00"] * 12)
        for i, status in enumerate(statuses):
            last = i == len(statuses) - 1
            report = {
                "loan_id": row["loan_id"],
                "period": _month(row["first_payment"], loan.get("start", 0) + i),
                "delinquency": status,
                "loan_age": str(loan.get("ages", range(len(statuses)))[i]),
                "zero_balance_code": (loan.get("zero") or "") if last else "",
            }
            perf.append("|".join(report.get(c, "") for c in PERFORMANCE_FILE_COLUMNS))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"sample_{year}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"sample_orig_{year}.txt", "".join(f"{r}\n" for r in orig))
        z.writestr(f"sample_perf_{year}.txt", "".join(f"{r}\n" for r in perf))
    return path


@pytest.fixture(scope="session")
def write_year() -> Callable[[Path, int, list[dict[str, Any]]], Path]:
    return _write_year


def _credit_loans(year: int, count: int, seed: int) -> list[dict[str, Any]]:
    """Generated loans whose chance of default rises with LTV and DTI and falls with the score."""
    rng = np.random.default_rng([seed, year])
    loans = []
    for n in range(count):
        score, ltv, dti = rng.integers(560, 830), rng.integers(40, 97), rng.integers(10, 60)
        logit = -2.6 - 0.018 * (score - 700) + 0.03 * (ltv - 75) + 0.03 * (dti - 35)
        loan: dict[str, Any] = {
            "loan_id": f"F{year % 100:02d}Q{n % 4 + 1}{n:07d}",
            "first_payment": f"{year}{n % 4 * 3 + 2:02d}",
            "credit_score": str(score),
            "ltv": str(ltv),
            "cltv": str(ltv),
            "dti": "999" if rng.random() < 0.05 else str(dti),
            "mi_pct": "25" if ltv > 80 else "0",
            "upb": str(int(rng.integers(60, 700)) * 1000),
            "rate": f"{4 + 0.004 * (750 - score) + rng.normal(0, 0.3):.3f}",
            "term_months": "180" if rng.random() < 0.2 else "360",
            "borrowers": str(rng.integers(1, 4)),
            "occupancy": str(rng.choice(["P", "P", "P", "I", "S"])),
            "purpose": str(rng.choice(["P", "C", "N"])),
            "channel": str(rng.choice(["R", "R", "B", "C"])),
        }
        if rng.random() < 0.02:
            loan |= {"statuses": ["00"] * 5, "zero": "96"}
        elif rng.random() < 1 / (1 + np.exp(-logit)):
            loan["statuses"] = ["00"] * 6 + ["01", "02", "03", "04", "05", "06"]
        loans.append(loan)
    return loans


@pytest.fixture(scope="session")
def credit_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The built credit dataset folder for 28 years of generated loans; read-only for tests."""
    raw = tmp_path_factory.mktemp("freddie")
    for year in range(1999, 2027):
        _write_year(raw, year, _credit_loans(year, 400, seed=7))
    return build_loans(raw, tmp_path_factory.mktemp("runs") / "freddie-r48")


@pytest.fixture(scope="session")
def credit_artifacts(credit_run: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The scorecard (v1) and the gradient boosting challenger (v2); read-only for tests."""
    out = tmp_path_factory.mktemp("credit")
    return {
        kind: train(credit_run, kind, developer="anirud.dev", seed=5, trials=2, artifacts_dir=out)
        for kind in KINDS
    }
