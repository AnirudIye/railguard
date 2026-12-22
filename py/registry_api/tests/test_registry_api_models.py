import hashlib
import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import EndpointConnectionError
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session

from registry_api import app as app_module
from registry_api.app import create_app
from rg_common.inventory import (
    Deployment,
    DeploymentMode,
    Model,
    ModelVersion,
    Status,
)
from rg_common.settings import Settings


@pytest.fixture
def api(settings: Settings, s3: Any) -> TestClient:
    # moto only intercepts AWS hostnames; the real endpoint is the compose objectstore.
    aws = settings.model_copy(update={"s3_endpoint": "https://s3.amazonaws.com"})
    return TestClient(create_app(aws))


def _add_version(
    session: Session, s3: Any, art: Path, model: Model, version: int, status: Status
) -> ModelVersion:
    onnx = (art / "model.onnx").read_bytes()
    meta = json.loads((art / "model_meta.json").read_text())
    key = f"models/{model.name}/{version}/model.onnx"
    s3.put_object(Bucket="railguard", Key=key, Body=onnx)
    mv = ModelVersion(
        model_id=model.id,
        version=version,
        status=status,
        artifact_uri=f"s3://railguard/{key}",
        artifact_sha256=meta["onnx_sha256"],
        meta=meta,
        feature_spec_version="v1",
        developer="anirud.dev",
        git_commit="abc",
        dataset_sha256=meta["dataset_sha256"],
    )
    session.add(mv)
    session.flush()
    return mv


@pytest.fixture
def champion_v1(session: Session, registered: Model, s3: Any, small_artifacts: Path) -> None:
    v1 = _add_version(session, s3, small_artifacts, registered, 1, Status.DEPLOYED)
    session.add(
        Deployment(
            model_id=registered.id, version_id=v1.id, mode=DeploymentMode.CHAMPION, promoted_by="t"
        )
    )
    session.commit()


@pytest.fixture
def champion_v1_shadow_v2(
    session: Session, registered: Model, s3: Any, small_artifacts: Path
) -> None:
    for v, mode in ((1, DeploymentMode.CHAMPION), (2, DeploymentMode.SHADOW)):
        mv = _add_version(session, s3, small_artifacts, registered, v, Status.DEPLOYED)
        session.add(
            Deployment(model_id=registered.id, version_id=mv.id, mode=mode, promoted_by="t")
        )
    session.commit()


@pytest.fixture
def unmigrated_api(pg_template: str, settings: Settings) -> Iterator[TestClient]:
    name = f"rg_{uuid.uuid4().hex}"
    admin = create_engine(pg_template, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE {name}"))
    url = make_url(pg_template).set(database=name).render_as_string(hide_password=False)
    yield TestClient(create_app(settings.model_copy(update={"rg_database_url": url})))
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()


def test_champion_and_shadow(api: TestClient, champion_v1_shadow_v2: None) -> None:
    champion = api.get("/models/fraud_gbm/champion").json()
    assert champion["version"] == 1
    assert set(champion) == {"model_name", "version", "status", "artifact_sha256", "deployed_at"}
    assert api.get("/models/fraud_gbm/shadow").json()["version"] == 2
    assert api.get("/models/nope/champion").status_code == 404


def test_no_shadow_is_404(api: TestClient, champion_v1: None) -> None:
    assert api.get("/models/fraud_gbm/shadow").status_code == 404


def test_meta_and_artifact(api: TestClient, champion_v1: None) -> None:
    m = api.get("/models/fraud_gbm/versions/1/meta").json()
    body = api.get("/models/fraud_gbm/versions/1/artifact").content
    assert hashlib.sha256(body).hexdigest() == m["artifact_sha256"] == m["meta"]["onnx_sha256"]
    assert api.get("/models/fraud_gbm/versions/9/meta").status_code == 404
    assert api.get("/models/fraud_gbm/versions/9/artifact").status_code == 404


def test_artifact_is_passed_through_unverified(
    api: TestClient, champion_v1: None, s3: object
) -> None:  # D3
    s3.put_object(Bucket="railguard", Key="models/fraud_gbm/1/model.onnx", Body=b"tampered")  # type: ignore[attr-defined]
    assert api.get("/models/fraud_gbm/versions/1/artifact").content == b"tampered"


def test_missing_object_is_404(api: TestClient, champion_v1: None, s3: object) -> None:
    s3.delete_object(Bucket="railguard", Key="models/fraud_gbm/1/model.onnx")  # type: ignore[attr-defined]
    assert api.get("/models/fraud_gbm/versions/1/artifact").status_code == 404


def test_no_schema_is_503(unmigrated_api: TestClient) -> None:  # D9
    r = unmigrated_api.get("/models/fraud_gbm/champion")
    assert r.status_code == 503
    assert "detail" in r.json()
    assert unmigrated_api.get("/healthz").status_code == 200


@pytest.mark.parametrize("version", [0, 2**31, 10**30])
def test_a_version_no_row_can_have_is_404(api: TestClient, champion_v1: None, version: int) -> None:
    for what in ("meta", "artifact"):
        assert api.get(f"/models/fraud_gbm/versions/{version}/{what}").status_code == 404


def test_a_malformed_artifact_uri_is_404(
    api: TestClient, champion_v1: None, session: Session
) -> None:
    session.execute(text("UPDATE model_versions SET artifact_uri = 'model.onnx'"))
    session.commit()
    assert api.get("/models/fraud_gbm/versions/1/artifact").status_code == 404


def test_an_unreachable_database_is_503(settings: Settings) -> None:
    down = settings.model_copy(update={"rg_database_url": "postgresql+psycopg://x:x@127.0.0.1:1/x"})
    assert TestClient(create_app(down)).get("/models/fraud_gbm/champion").status_code == 503


def test_an_exhausted_pool_is_503(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(_: object) -> None:
        raise PoolTimeout("QueuePool limit reached")

    monkeypatch.setattr(app_module, "Session", full)
    assert api.get("/models/fraud_gbm/champion").status_code == 503


def test_an_unreachable_store_is_503(
    api: TestClient, champion_v1: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down:
        def get_object(self, **_: str) -> None:
            raise EndpointConnectionError(endpoint_url="http://objectstore:8333")

    monkeypatch.setattr(app_module, "s3_client", lambda _: Down())
    assert api.get("/models/fraud_gbm/versions/1/artifact").status_code == 503


def test_a_postgres_restart_costs_no_request(
    api: TestClient, champion_v1: None, session: Session
) -> None:
    assert api.get("/models/fraud_gbm/champion").status_code == 200
    session.execute(text(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = current_database() AND pid <> pg_backend_pid()"
    ))  # fmt: skip
    assert api.get("/models/fraud_gbm/champion").status_code == 200
