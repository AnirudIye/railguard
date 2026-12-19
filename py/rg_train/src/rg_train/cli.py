"""rg-train: training and baselines. All data is synthetic."""

import json
from pathlib import Path
from typing import Annotated

import polars as pl
import typer
from sqlalchemy.orm import Session, sessionmaker

from rg_common.inventory import make_engine
from rg_common.objectstore import s3_client
from rg_common.settings import Settings
from rg_train.baseline import baseline_metrics, score_matured
from rg_train.dataset import build_dataset
from rg_train.evaluate import BANNER
from rg_train.export import score_fixture
from rg_train.honesty import ground_truth_summary
from rg_train.run import ParityError, run
from rg_train.submit import SubmitError, submit
from rg_train.worker import work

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


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2%}"


@app.command("run")
def run_cmd(
    run_dir: Annotated[Path, typer.Option("--run", exists=True, file_okay=False)],
    as_of_day: Annotated[int, typer.Option("--as-of-day", min=1)],
    seed: Annotated[int, typer.Option(help="Seeds the search, sampling and bootstrap")] = 20270104,
    trials: Annotated[int, typer.Option(min=1)] = 30,
    search_sample: Annotated[
        float, typer.Option("--search-sample", min=0.01, max=1.0, help="Legit-row share per trial")
    ] = 0.25,
    artifacts: Annotated[Path, typer.Option("--artifacts", file_okay=False)] = Path("artifacts"),
    open_report: Annotated[bool, typer.Option("--open/--no-open", help="Open eval.html")] = False,
    feature_spec: Annotated[
        str, typer.Option("--feature-spec", help="Feature spec version: v1, or v2 (capped ages)")
    ] = "v2",
) -> None:
    """Train, evaluate and export the fraud model as of AS_OF_DAY into a new artifacts/v<N>/."""
    try:
        out = run(
            run_dir,
            as_of_day,
            developer=Settings().rg_developer_identity,  # type: ignore[call-arg]
            seed=seed,
            trials=trials,
            search_sample=search_sample,
            artifacts_dir=artifacts,
            feature_spec=feature_spec,
        )
    except ParityError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    evaluation = json.loads((out / "eval.json").read_text())
    typer.echo(BANNER)
    typer.echo(f"Out-of-time test split, days {evaluation['split_days']['test']}:")
    header = f"{'model':<21}{'PR-AUC [95% CI]':<26}{'recall':>9}{'precision':>11}"
    typer.echo(header + f"{'value det.':>12}")
    for name, m in evaluation["models"].items():
        ci, at = m["pr_auc_ci"], m["at_t_hold"]
        band = f"[{ci['low']:.3f}, {ci['high']:.3f}]" if ci["low"] is not None else ""
        pr = "n/a" if m["pr_auc"] is None else f"{m['pr_auc']:.3f}"
        typer.echo(
            f"{name:<21}{pr + ' ' + band:<26}{_pct(at['recall']):>9}"
            f"{_pct(at['precision']):>11}{_pct(at['value_detection_rate']):>12}"
        )
    parity = evaluation["run"]["onnx_parity_max_abs_diff"]
    typer.echo(f"PAR-001: max |onnx - sklearn| = {parity:.3g} (limit 1e-5)")
    typer.echo(f"artifacts: {out}")
    if open_report:
        typer.launch(str(out / "eval.html"))


@app.command("score-fixture")
def score_fixture_cmd(
    fixture: Annotated[Path, typer.Option("--fixture", exists=True, file_okay=False)],
    model: Annotated[Path, typer.Option("--model", exists=True, file_okay=False)],
    out: Annotated[Path, typer.Option("--out", dir_okay=False)],
) -> None:
    """Score a parity fixture's expected features with an artifacts/v<N> model folder."""
    typer.echo(json.dumps({"out": str(out), "rows": score_fixture(fixture, model, out)}))


@app.command("submit")
def submit_cmd(
    artifact_dir: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
) -> None:
    """Upload an artifacts/v<N> folder and add it to the inventory as SUBMITTED."""
    settings = Settings()  # type: ignore[call-arg]
    engine = make_engine(settings.database_url)
    try:
        with Session(engine) as session:
            version = submit(artifact_dir, session, s3_client(settings), settings.s3_bucket,
                             developer=settings.rg_developer_identity)  # fmt: skip
            session.commit()
            name = version.meta["model_name"]
            typer.echo(f"{name} v{version.version} SUBMITTED")
            typer.echo(f"s3://{settings.s3_bucket}/models/{name}/{version.version}/")
    except SubmitError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    finally:
        engine.dispose()


@app.command("worker")
def worker_cmd(
    run_dir: Annotated[Path, typer.Option("--run", exists=True, file_okay=False)],
    once: Annotated[bool, typer.Option("--once")] = False,
    poll_s: Annotated[float, typer.Option("--poll-s", min=0.1)] = 10,
    sim_day: Annotated[int | None, typer.Option("--sim-day", min=1)] = None,
    artifacts: Annotated[Path, typer.Option("--artifacts", file_okay=False)] = Path("artifacts"),
    lease_s: Annotated[int, typer.Option("--lease-s", min=1)] = 7200,
) -> None:
    """Poll the retrain queue: wait for labels, train a challenger, submit it."""
    engine = make_engine(Settings().database_url)  # type: ignore[call-arg]
    try:
        work(sessionmaker(engine), run_dir=run_dir, artifacts=artifacts, once=once,
             poll_s=poll_s, sim_day=sim_day, lease_s=lease_s)  # fmt: skip
    finally:
        engine.dispose()
