"""rg-train: training and baselines. All data is synthetic."""

import json
from pathlib import Path
from typing import Annotated

import polars as pl
import typer

from rg_train.baseline import baseline_metrics, score_matured
from rg_train.dataset import build_dataset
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


@app.command("build-dataset")
def build_dataset_cmd(
    run: Annotated[Path, typer.Option("--run", exists=True, file_okay=False)],
    as_of_day: Annotated[int, typer.Option("--as-of-day", min=1)],
    out: Annotated[Path, typer.Option("--out", dir_okay=False, help="Parquet file to write")],
) -> None:
    """Build the training dataset as of AS_OF_DAY (matured payments, labels known by then, time
    splits) and write it to OUT."""
    data = build_dataset(run, as_of_day)
    out.parent.mkdir(parents=True, exist_ok=True)
    data.frame.write_parquet(out, compression="zstd")
    counts = data.frame.group_by("split").agg(rows=pl.len(), fraud=pl.col("is_fraud").sum())
    by_split = {r["split"]: {"rows": r["rows"], "fraud": r["fraud"]} for r in counts.to_dicts()}
    summary = {
        "run_id": data.run_id,
        "as_of_day": as_of_day,
        "rows": data.frame.height,
        "by_split": {
            s: by_split.get(s, {"rows": 0, "fraud": 0}) for s in ("train", "valid", "test")
        },
        "splits": {
            "train": data.splits.train,
            "valid": data.splits.valid,
            "test": data.splits.test,
        },
        "dataset_sha256": data.sha256,
    }
    typer.echo(json.dumps(summary, indent=2))
