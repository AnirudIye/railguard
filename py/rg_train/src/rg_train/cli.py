"""rg-train: training and baselines. All data is synthetic."""

import json
from pathlib import Path
from typing import Annotated

import typer

from rg_train.baseline import baseline_metrics, score_matured
from rg_train.honesty import ground_truth_summary

app = typer.Typer(help="Railguard training and baselines. All data is synthetic.")


@app.callback()
def _train() -> None:
    """Railguard training and baselines. All data is synthetic."""


@app.command("baseline")
def baseline_cmd(
    run: Annotated[Path, typer.Option("--run", exists=True, file_okay=False)],
    as_of_day: Annotated[int, typer.Option("--as-of-day", min=1)],
) -> None:
    """Rules-only baseline (R001-R004) on payments matured as of AS_OF_DAY, then the honesty
    numbers against ground truth."""
    scored = score_matured(run, as_of_day)
    out = {
        "as_of_day": as_of_day,
        "baseline": baseline_metrics(scored),
        "honesty": ground_truth_summary(run, as_of_day, scored.filter("held")["uetr"].to_list()),
    }
    typer.echo(json.dumps(out, indent=2))
