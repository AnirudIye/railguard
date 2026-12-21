"""rg-credit: the batch credit default model on Freddie Mac loan data (ADR-016)."""

import json
from pathlib import Path
from typing import Annotated

import typer

from rg_common.settings import Settings
from rg_credit.dataset import RUN_ID, build_loans
from rg_credit.run import BANNER, Kind, hide_small, train

app = typer.Typer(help=BANNER)


@app.callback()
def _credit() -> None:
    """Freddie Mac loan data. Batch only."""


def _count(count: int) -> str:
    shown = hide_small(count)
    return f"{shown:,}" if isinstance(shown, int) else shown


@app.command("build")
def build_cmd(
    raw: Annotated[Path, typer.Option("--raw", exists=True, file_okay=False)] = Path(
        "data/freddie/raw"
    ),
    out: Annotated[Path, typer.Option("--out", file_okay=False)] = Path("data/runs") / RUN_ID,
) -> None:
    """Label every loan in the sample files and write OUT, then print counts by year."""
    build_loans(raw, out)
    typer.echo(BANNER)
    typer.echo(f"{'year':>6}{'loans':>10}{'defaults':>10}{'rate':>9}{'unknown':>10}")
    for year, n in json.loads((out / "manifest.json").read_text())["years"].items():
        known = n["loans"] - n["unknown"]
        rate = f"{n['defaults'] / known:.3%}" if n["defaults"] >= 10 else "n/a"
        typer.echo(
            f"{year:>6}{n['loans']:>10,}{_count(n['defaults']):>10}{rate:>9}"
            f"{_count(n['unknown']):>10}"
        )


@app.command("train")
def train_cmd(
    kind: Annotated[Kind, typer.Option("--kind", help="scorecard (champion) or gbm (challenger)")],
    run: Annotated[Path, typer.Option("--run", exists=True, file_okay=False)] = Path("data/runs")
    / RUN_ID,
    seed: Annotated[int, typer.Option(help="Seeds the search, sampling and bootstrap")] = 20270104,
    trials: Annotated[int, typer.Option(min=1, help="Search trials for the gbm")] = 30,
    artifacts: Annotated[Path, typer.Option("--artifacts", file_okay=False)] = Path(
        "artifacts/credit"
    ),
) -> None:
    """Train, evaluate and export one version into a new ARTIFACTS/v<N>/, and print the folder."""
    out = train(
        run,
        kind,
        developer=Settings().rg_developer_identity,  # type: ignore[call-arg]
        seed=seed,
        trials=trials,
        artifacts_dir=artifacts,
    )
    typer.echo(BANNER)
    typer.echo(f"artifacts: {out}")
