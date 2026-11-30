"""Command-line entry points: rg-sim (simulator) and rg-load (collector). Synthetic data only."""

import json
from pathlib import Path
from typing import Annotated

import typer

from rg_sim.config import load_config
from rg_sim.generate import generate

sim_app = typer.Typer(help="Railguard synthetic payment simulator. All data is synthetic.")
load_app = typer.Typer(help="Railguard decision collector and load tools.")


@sim_app.callback()
def _sim() -> None:
    """Railguard synthetic payment simulator. All data is synthetic."""


@load_app.callback()
def _load() -> None:
    """Railguard decision collector and load tools."""


@sim_app.command("generate")
def generate_cmd(
    config: Annotated[Path, typer.Option("--config", exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", help="Run folder, e.g. data/runs/<run_id>")],
) -> None:
    """Generate a world into OUT: accounts.parquet, payments.parquet, manifest.json."""
    manifest = generate(load_config(config), out)
    typer.echo(json.dumps({"run_id": manifest["run_id"], "counts": manifest["counts"]}))
