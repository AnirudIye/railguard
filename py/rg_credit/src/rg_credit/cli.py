"""rg-credit: the batch credit default model on Freddie Mac loan data (ADR-016)."""

import json
from pathlib import Path
from typing import Annotated

import typer

from rg_credit.dataset import RUN_ID, build_loans

BANNER = (
    "Freddie Mac loan data, for non-commercial research. Batch only: this model never scores live."
)

app = typer.Typer(help=BANNER)


@app.callback()
def _credit() -> None:
    """Freddie Mac loan data. Batch only."""


def hide_small(count: int) -> str:
    """Freddie Mac's terms: nothing printed may single out a loan, so 1 to 9 show as <10."""
    return "<10" if 0 < count < 10 else f"{count:,}"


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
            f"{year:>6}{n['loans']:>10,}{hide_small(n['defaults']):>10}{rate:>9}"
            f"{hide_small(n['unknown']):>10}"
        )
