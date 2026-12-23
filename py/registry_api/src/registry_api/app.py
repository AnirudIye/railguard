"""Read-only view of the model inventory for the scorer (spec 4.1).

The artifact is read fully into memory, then sent as stored: the scorer recomputes the sha256 and
is the gate (plan D3).
A database or object store that can't answer, or a schema that isn't migrated yet, is 503 so the
scorer reads "registry unavailable", never "no champion" (plan D9).
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session

from registry_api.publisher import Publisher
from rg_common.inventory import (
    Deployment,
    DeploymentMode,
    Finding,
    FindingStatus,
    LifecycleEvent,
    Model,
    ModelVersion,
    Severity,
    make_engine,
)
from rg_common.objectstore import parse_s3_uri, s3_client
from rg_common.settings import Settings


class _InventoryCollector(Collector):
    """Two short queries per scrape in a fresh session; a failure exports inventory_up 0."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def collect(self) -> Iterator[GaugeMetricFamily]:
        findings = GaugeMetricFamily(
            "railguard_open_findings", "Open findings by severity.", labels=["severity"]
        )
        pending = GaugeMetricFamily(
            "railguard_lifecycle_outbox_pending", "Lifecycle events not yet published."
        )
        up = GaugeMetricFamily("railguard_inventory_up", "1 when the inventory queries worked.")
        try:
            with Session(self.engine) as session:
                counts = dict(
                    session.execute(
                        select(Finding.severity, func.count())
                        .where(Finding.status == FindingStatus.OPEN)
                        .group_by(Finding.severity)
                    ).all()
                )
                n_pending = session.scalar(
                    select(func.count()).where(LifecycleEvent.published_at.is_(None))
                )
        except SQLAlchemyError:
            up.add_metric([], 0)
            yield up
            return
        for severity in Severity:
            findings.add_metric([severity.value], counts.get(severity, 0))
        pending.add_metric([], n_pending or 0)
        up.add_metric([], 1)
        yield from (findings, pending, up)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()  # type: ignore[call-arg]
    engine = make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        publisher = Publisher(settings) if settings.rg_publisher else None
        if publisher:
            publisher.start()
        yield
        if publisher:
            publisher.stop()

    app = FastAPI(title="railguard-registry-api", lifespan=lifespan)

    @contextmanager
    def db() -> Iterator[Session]:
        try:
            with Session(engine) as session:
                yield session
        except (DBAPIError, PoolTimeout) as e:
            cause = type(getattr(e, "orig", e)).__name__
            raise HTTPException(503, f"inventory unavailable: {cause}") from e

    def version_row(session: Session, name: str, version: int) -> ModelVersion:
        row = None
        if 0 < version < 2**31:  # past int4 Postgres raises, which would read as unavailable
            row = session.scalars(
                select(ModelVersion)
                .join(Model, Model.id == ModelVersion.model_id)
                .where(Model.name == name, ModelVersion.version == version)
            ).first()
        if row is None:
            raise HTTPException(404, f"no version {version} of {name}")
        return row

    def open_deployment(name: str, mode: DeploymentMode) -> dict[str, Any]:
        with db() as session:
            row = session.execute(
                select(ModelVersion, Deployment.started_at)
                .join(Deployment, Deployment.version_id == ModelVersion.id)
                .join(Model, Model.id == Deployment.model_id)
                .where(Model.name == name, Deployment.mode == mode, Deployment.ended_at.is_(None))
            ).one_or_none()  # uq_deployments_one_open
            if row is None:
                raise HTTPException(404, f"no {mode.value.lower()} for {name}")
            mv, started_at = row
            return {
                "model_name": name,
                "version": mv.version,
                "status": mv.status.value,
                "artifact_sha256": mv.artifact_sha256,
                "deployed_at": started_at,
            }

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    registry = CollectorRegistry()
    registry.register(_InventoryCollector(engine))

    @app.get("/metrics")
    def metrics() -> Response:
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    @app.get("/models/{name}/champion")
    def champion(name: str) -> dict[str, Any]:
        return open_deployment(name, DeploymentMode.CHAMPION)

    @app.get("/models/{name}/shadow")
    def shadow(name: str) -> dict[str, Any]:
        return open_deployment(name, DeploymentMode.SHADOW)

    @app.get("/models/{name}/versions/{version}/meta")
    def meta(name: str, version: int) -> dict[str, Any]:
        with db() as session:
            mv = version_row(session, name, version)
            return {
                "model_name": name,
                "version": mv.version,
                "status": mv.status.value,
                "artifact_sha256": mv.artifact_sha256,
                "meta": mv.meta,
            }

    @app.get("/models/{name}/versions/{version}/artifact")
    def artifact(name: str, version: int) -> Response:
        with db() as session:
            uri = version_row(session, name, version).artifact_uri
        try:
            bucket, key = parse_s3_uri(uri)
        except ValueError as e:
            raise HTTPException(404, str(e)) from e
        try:
            body = s3_client(settings).get_object(Bucket=bucket, Key=key)["Body"].read()
        except ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                raise HTTPException(404, f"no artifact at {uri}") from e
            raise HTTPException(503, "object store unavailable") from e
        except BotoCoreError as e:
            raise HTTPException(503, "object store unavailable") from e
        return Response(body, media_type="application/octet-stream")

    return app
