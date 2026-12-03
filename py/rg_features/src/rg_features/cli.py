"""rg-features: feature tooling. All data is synthetic."""

import json
from pathlib import Path
from typing import Annotated

import typer

from rg_features.fixture import export_fixture

app = typer.Typer(help="Railguard feature tooling. All data is synthetic.")


@app.callback()
def _features() -> None:
    """Railguard feature tooling. All data is synthetic."""


@app.command("export-fixture")
def export_fixture_cmd(
    run: Annotated[Path, typer.Option("--run", exists=True, file_okay=False)],
    out: Annotated[Path, typer.Option("--out", file_okay=False)],
    from_day: Annotated[int | None, typer.Option("--from-day", min=1)] = None,
    count: Annotated[int | None, typer.Option(min=1)] = None,
    accounts: Annotated[int | None, typer.Option(min=1)] = None,
    seed: int = 0,
    edges: Annotated[bool, typer.Option("--edges", help="Append the edge stream")] = False,
    gzip_files: Annotated[bool, typer.Option("--gzip")] = False,
) -> None:
    """Write a parity fixture: pacs.008 events and their reference features (spec 8.3)."""
    counts = export_fixture(
        run, out, slice_from_day=from_day, count=count, accounts=accounts, seed=seed,
        edges=edges, gzip_files=gzip_files,
    )  # fmt: skip
    typer.echo(json.dumps({"out": str(out)} | counts))
