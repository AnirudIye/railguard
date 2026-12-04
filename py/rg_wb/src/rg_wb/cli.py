"""rg-wb: the model-risk workbench. All data is synthetic."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

import typer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rg_common.inventory import (
    Approval,
    AuditLog,
    Finding,
    FindingStatus,
    Level,
    Model,
    ModelVersion,
    Severity,
    ValidationRun,
    make_engine,
)
from rg_common.settings import Settings
from rg_wb import actions
from rg_wb import db as wb_db
from rg_wb.identity import IdentityError, resolve

app = typer.Typer(help="Railguard model-risk workbench. All data is synthetic.")
db_app = typer.Typer(help="Inventory database.")
model_app = typer.Typer(help="Registered models.")
version_app = typer.Typer(help="Model versions.")
finding_app = typer.Typer(help="Validation and monitoring findings.")
audit_app = typer.Typer(help="The audit log.")
app.add_typer(db_app, name="db")
app.add_typer(model_app, name="model")
app.add_typer(version_app, name="version")
app.add_typer(finding_app, name="finding")
app.add_typer(audit_app, name="audit")


@app.callback()
def _wb(
    ctx: typer.Context,
    as_: Annotated[
        str | None, typer.Option("--as", help="Acting identity, else RG_IDENTITY.")
    ] = None,
) -> None:
    """Railguard model-risk workbench. All data is synthetic."""
    ctx.obj = as_


@contextmanager
def _work(ctx: typer.Context, *, write: bool = False) -> Iterator[tuple[Session, str]]:
    """A session (committed on success) and the acting identity; refusals exit 1 on stderr."""
    settings = Settings()  # type: ignore[call-arg]
    engine = make_engine(settings.database_url)
    try:
        with Session(engine) as session:
            actor = resolve(ctx.obj, settings) if write else ""
            yield session, actor
            session.commit()
    except (actions.ActionError, IdentityError) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e
    finally:
        engine.dispose()


def _model(session: Session, name: str) -> Model:
    model = session.scalar(select(Model).where(Model.name == name))
    if model is None:
        raise actions.ActionError(f"no model named {name!r}")
    return model


def _version(session: Session, name: str, number: int) -> ModelVersion:
    model = _model(session, name)
    mv = session.scalar(
        select(ModelVersion).where(
            ModelVersion.model_id == model.id, ModelVersion.version == number
        )
    )
    if mv is None:
        raise actions.ActionError(f"{name} has no version {number}")
    return mv


@db_app.command("upgrade")
def upgrade_cmd() -> None:
    """Migrate the inventory database to the latest revision."""
    wb_db.upgrade(Settings().database_url)  # type: ignore[call-arg]


@model_app.command("register")
def model_register(
    ctx: typer.Context,
    name: Annotated[str, typer.Option()],
    purpose: Annotated[str, typer.Option()],
    materiality: Annotated[Level, typer.Option(case_sensitive=False)],
    complexity: Annotated[Level, typer.Option(case_sensitive=False)],
) -> None:
    """Register a model; its risk tier follows from materiality and complexity."""
    with _work(ctx, write=True) as (session, actor):
        m = actions.register_model(
            session,
            actor=actor,
            name=name,
            purpose=purpose,
            materiality=materiality,
            complexity=complexity,
        )
        typer.echo(f"registered {m.name}: Tier {m.risk_tier}")


@version_app.command("list")
def version_list(ctx: typer.Context, name: str) -> None:
    """List a model's versions."""
    with _work(ctx) as (session, _):
        model = _model(session, name)
        for v in session.scalars(
            select(ModelVersion)
            .where(ModelVersion.model_id == model.id)
            .order_by(ModelVersion.version)
        ):
            typer.echo(
                f"{name} v{v.version}  {v.status.value}  {v.developer}  {v.created_at:%F %R}"
            )


@version_app.command("show")
def version_show(ctx: typer.Context, name: str, version: int) -> None:
    """Show one version: status, hashes, latest run, open findings and approval."""
    with _work(ctx) as (session, _):
        v = _version(session, name, version)
        typer.echo(f"{name} v{v.version}  {v.status.value}")
        typer.echo(f"developer:  {v.developer}")
        typer.echo(f"artifact:   {v.artifact_sha256}")
        typer.echo(f"dataset:    {v.dataset_sha256}")
        typer.echo(f"git commit: {v.git_commit}")
        run = session.scalar(
            select(ValidationRun)
            .where(ValidationRun.version_id == v.id)
            .order_by(ValidationRun.id.desc())
        )
        typer.echo(f"latest run: {run.result.value if run and run.result else 'none'}")
        counts = session.execute(
            select(Finding.severity, func.count())
            .where(Finding.version_id == v.id, Finding.status == FindingStatus.OPEN)
            .group_by(Finding.severity)
        ).all()
        by_sev = {sev: n for sev, n in counts}
        typer.echo(
            "open findings: "
            + (", ".join(f"{s.value} {by_sev[s]}" for s in Severity if s in by_sev) or "none")
        )
        approval = session.scalar(
            select(Approval).where(Approval.version_id == v.id).order_by(Approval.id.desc())
        )
        if approval:
            typer.echo(f"approval:   {approval.decision.value} by {approval.approver}")


@finding_app.command("list")
def finding_list(
    ctx: typer.Context,
    model: Annotated[str | None, typer.Option()] = None,
    version: Annotated[int | None, typer.Option()] = None,
    status: Annotated[FindingStatus | None, typer.Option(case_sensitive=False)] = None,
) -> None:
    """List findings, optionally filtered."""
    with _work(ctx) as (session, _):
        q = select(Finding).order_by(Finding.id)
        if model:
            q = q.where(Finding.model_id == _model(session, model).id)
        if version is not None:
            if not model:
                raise actions.ActionError("--version needs --model")
            q = q.where(Finding.version_id == _version(session, model, version).id)
        if status:
            q = q.where(Finding.status == status)
        for f in session.scalars(q):
            typer.echo(f"{f.id}  {f.status.value}  {f.severity.value}  {f.title}")


@finding_app.command("open")
def finding_open(
    ctx: typer.Context,
    model: Annotated[str, typer.Option()],
    version: Annotated[int, typer.Option()],
    severity: Annotated[Severity, typer.Option(case_sensitive=False)],
    title: Annotated[str, typer.Option()],
    detail: Annotated[str, typer.Option()],
) -> None:
    """Open a finding against a model version."""
    with _work(ctx, write=True) as (session, actor):
        f = actions.open_finding(
            session,
            actor=actor,
            model=_model(session, model),
            version=version,
            severity=severity,
            title=title,
            detail=detail,
        )
        typer.echo(f"opened finding {f.id}")


@finding_app.command("close")
def finding_close(
    ctx: typer.Context, finding_id: int, resolution: Annotated[str, typer.Option()]
) -> None:
    """Close a finding with a resolution; not by the version's developer."""
    with _work(ctx, write=True) as (session, actor):
        actions.close_finding(session, actor=actor, finding_id=finding_id, resolution=resolution)
        typer.echo(f"closed finding {finding_id}")


@audit_app.command("tail")
def audit_tail(ctx: typer.Context, n: Annotated[int, typer.Option("-n")] = 20) -> None:
    """Show the last N audit entries, oldest first."""
    with _work(ctx) as (session, _):
        rows = session.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(n)).all()
        for r in reversed(rows):
            typer.echo(
                f"{r.at:%F %T}  {r.actor}  {r.action}  {r.entity} {r.entity_id}  {r.payload}"
            )
