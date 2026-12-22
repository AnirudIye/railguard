import hashlib
import json
import shlex
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import boto3
import pytest
from moto import mock_aws
from sqlalchemy.orm import Session
from typer.testing import CliRunner, Result

from rg_common.inventory import (
    Deployment,
    DeploymentMode,
    Finding,
    FindingSource,
    Level,
    Model,
    ModelVersion,
    Severity,
    Status,
    TestStatus,
)
from rg_common.objectstore import put_bytes, s3_uri
from rg_common.settings import Settings
from rg_train.dataset import Dataset, build_dataset
from rg_train.submit import SUBMITTED_FILES, submit
from rg_wb import validate as validate_module
from rg_wb.cli import app
from rg_wb.evidence import Evidence, gather
from rg_wb.suite import CATALOGUE_ORDER, TESTS, Outcome, load_thresholds
from rg_wb.validate import validate

# The Python fake of scorer.jar, so the Python tests never need the jar (Ruling R11).
FAKE_SCORER_CMD = (
    f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).with_name('fake_scorer.py')))}"
)


@pytest.fixture
def settings(settings: Settings) -> Settings:
    """The shared settings with scorer.jar replaced by its Python fake."""
    return settings.model_copy(update={"rg_scorer_cmd": FAKE_SCORER_CMD})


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
    version = submit(small_artifacts, session, s3, "railguard", developer="anirud.dev")
    session.commit()  # the CLI opens its own connection
    return version


@pytest.fixture
def submit_eval(
    registered: Model, session: Session, s3: Any, small_artifacts: Path, tmp_path: Path
) -> Callable[[bytes | dict[str, Callable[[Any], Any]]], ModelVersion]:
    """Submits the small model as version 1 with a different eval.json, the way a developer whose
    numbers differ would submit it: either these bytes, or the real one with each dotted path's
    value replaced by fn(value)."""

    def make(edits: bytes | dict[str, Callable[[Any], Any]]) -> ModelVersion:
        folder = tmp_path / "submitted"
        shutil.copytree(small_artifacts, folder)
        if isinstance(edits, dict):
            body = json.loads((folder / "eval.json").read_bytes())
            for path, fn in edits.items():
                *parents, last = path.split(".")
                node = body
                for step in parents:
                    node = node[step]
                node[last] = fn(node[last])
            edits = json.dumps(body).encode()
        (folder / "eval.json").write_bytes(edits)
        version = submit(folder, session, s3, "railguard", developer="anirud.dev")
        session.commit()
        return version

    return make


@pytest.fixture(scope="session")
def small_evidence(small_artifacts: Path, small_run: Path) -> Evidence:
    """gather() on the small model, once per session (Ruling R2). The version is never persisted
    and the object store lives only while gather() reads it, so no function fixture is needed."""
    meta = json.loads((small_artifacts / "model_meta.json").read_text())
    prefix = f"models/{meta['model_name']}/{meta['version']}"
    version = ModelVersion(
        version=meta["version"],
        artifact_uri=s3_uri("railguard", f"{prefix}/model.onnx"),
        artifact_sha256=meta["onnx_sha256"],
        meta=meta,
        dataset_sha256=meta["dataset_sha256"],
    )
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_user="test",
        postgres_password="test",
        postgres_db="test",
        s3_access_key="test",
        s3_secret_key="test",
        rg_runs_dir=small_run.parent,
        rg_scorer_cmd=FAKE_SCORER_CMD,
    )
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="railguard")
        for name in SUBMITTED_FILES:
            put_bytes(
                client, "railguard", f"{prefix}/{name}", (small_artifacts / name).read_bytes()
            )
        submitted = {
            name: hashlib.sha256((small_artifacts / name).read_bytes()).hexdigest()
            for name in SUBMITTED_FILES
        }
        tolerance = load_thresholds()["recompute_tolerance"]
        ev = gather(version, client, settings, submitted=submitted, tolerance=tolerance)
    for array in (*ev.raw.values(), ev.calibrated, ev.held):  # every test shares them
        array.setflags(write=False)
    return ev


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


@pytest.fixture(scope="session")
def dev_dataset(small_run: Path) -> Dataset:
    """The dataset rebuilt from the small world as of day 70, once per session."""
    return build_dataset(small_run, 70)


@pytest.fixture(autouse=True)
def no_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    """validate writes no PDF in these tests, so a host where WeasyPrint loads gets the same
    results as one where it doesn't. test_the_pdf_is_stored_when_weasyprint_renders undoes it."""
    monkeypatch.setattr(validate_module, "render_pdf", lambda _: None)


@pytest.fixture
def stub_suite(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Replaces the suite validate runs (Ruling R9): the tests named run for real, with the
    thresholds validate passes them; every other test PASSes."""

    def install(*real: str) -> None:
        def run_suite(ev: Evidence, tier: int, thresholds: Any) -> dict[str, Outcome]:
            return {
                t: TESTS[t].run(ev, thresholds)
                if t in real
                else Outcome(TestStatus.PASS, 0.0, "stub")
                for t in CATALOGUE_ORDER
            }

        monkeypatch.setattr(validate_module, "run_suite", run_suite)

    return install


@pytest.fixture
def validated(
    settings: Settings,
    session: Session,
    s3: Any,
    submitted: ModelVersion,
    stub_suite: Callable[..., None],
) -> ModelVersion:
    """submitted, then validated with every test passing: VALIDATED_PASS, committed."""
    stub_suite()
    validate(session, s3, settings, name="fraud_gbm", version=1, actor="anirud.validator")
    return submitted


@pytest.fixture
def add_version(session: Session, registered: Model) -> Callable[..., ModelVersion]:
    """Adds version `number` to fraud_gbm directly, in the given status; committed."""

    def make(number: int, status: Status) -> ModelVersion:
        version = ModelVersion(
            model_id=registered.id,
            version=number,
            status=status,
            artifact_uri=f"s3://railguard/models/fraud_gbm/{number}/model.onnx",
            artifact_sha256=f"{number}" * 64,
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
def approved(add_version: Callable[..., ModelVersion]) -> ModelVersion:
    return add_version(1, Status.APPROVED)


@pytest.fixture
def champion_v1(session: Session, add_version: Callable[..., ModelVersion]) -> ModelVersion:
    v1 = add_version(1, Status.DEPLOYED)
    session.add(Deployment(model_id=v1.model_id, version_id=v1.id, mode=DeploymentMode.CHAMPION,
                           promoted_by="x.val"))  # fmt: skip
    session.commit()
    return v1


@pytest.fixture
def approved_v2(
    champion_v1: ModelVersion, add_version: Callable[..., ModelVersion]
) -> ModelVersion:
    return add_version(2, Status.APPROVED)


@pytest.fixture
def approved_v2_with_open_high(session: Session, approved_v2: ModelVersion) -> ModelVersion:
    session.add(
        Finding(
            model_id=approved_v2.model_id,
            version_id=approved_v2.id,
            source=FindingSource.VALIDATION,
            severity=Severity.HIGH,
            title="t",
            detail="d",
        )
    )
    session.commit()
    return approved_v2
