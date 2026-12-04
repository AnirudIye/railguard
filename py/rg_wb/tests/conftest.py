from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner, Result

from rg_common.inventory import Level, Model, ModelVersion, Status
from rg_train.submit import submit
from rg_wb.cli import app


@pytest.fixture
def version_in(session: Session) -> Callable[[Status], ModelVersion]:
    def make(status: Status) -> ModelVersion:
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
        version = ModelVersion(
            model_id=model.id,
            version=1,
            status=status,
            artifact_uri="s3://railguard/models/fraud_gbm/1/model.onnx",
            artifact_sha256="0" * 64,
            meta={},
            feature_spec_version="1",
            developer="anirud.dev",
            git_commit="abc1234",
            dataset_sha256="1" * 64,
        )
        session.add(version)
        session.commit()
        return version

    return make


@pytest.fixture
def submitted(registered: Model, session: Session, s3: Any, small_artifacts: Path) -> ModelVersion:
    version = submit(small_artifacts, session, s3, "railguard")
    session.commit()  # the CLI opens its own connection
    return version


@pytest.fixture
def cli(db_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """Runs rg-wb against the test database. cwd is an empty tmp dir so a developer's .env
    is never read, and RG_IDENTITY is dropped from the environment."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RG_IDENTITY", raising=False)
    env = {
        "RG_DATABASE_URL": db_url,
        "POSTGRES_USER": "test",
        "POSTGRES_PASSWORD": "test",
        "POSTGRES_DB": "test",
        "S3_ACCESS_KEY": "test",
        "S3_SECRET_KEY": "test",
    }
    runner = CliRunner()
    return lambda *args: runner.invoke(app, list(args), env=env)
