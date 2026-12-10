"""Command-line entry points: rg-sim (simulator) and rg-load (collector). Synthetic data only."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Annotated

import typer

from rg_sim import bench
from rg_sim.collect import collect
from rg_sim.config import load_config
from rg_sim.generate import generate
from rg_sim.hwinfo import hwinfo
from rg_sim.inject import inject
from rg_sim.replay import load_run, replay
from rg_sim.report import build_report, render
from rg_sim.tail import tail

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
    seed: Annotated[int | None, typer.Option(help="Override the config's seed")] = None,
) -> None:
    """Generate a world into OUT: accounts.parquet, payments.parquet, manifest.json."""
    sim_config = load_config(config)
    if seed is not None:
        sim_config = sim_config.model_copy(update={"seed": seed})
    manifest = generate(sim_config, out)
    typer.echo(json.dumps({"run_id": manifest["run_id"], "counts": manifest["counts"]}))


Bootstrap = Annotated[
    str, typer.Option("--bootstrap", envvar="RG_KAFKA_BOOTSTRAP", help="Kafka host listener")
]
RunDir = Annotated[Path, typer.Option("--run", exists=True, file_okay=False, help="Run folder")]


@sim_app.command("replay")
def replay_cmd(
    run: RunDir,
    speed: Annotated[str, typer.Option(help='Sim seconds per real second, or "max"')] = "60",
    rate: Annotated[float | None, typer.Option(help="Cap on payments per second")] = None,
    from_day: Annotated[int | None, typer.Option("--from-day")] = None,
    to_day: Annotated[int | None, typer.Option("--to-day")] = None,
    validate_fraction: Annotated[float, typer.Option("--validate-fraction")] = 0.01,
    duration: Annotated[str | None, typer.Option(help="Stop after 90, 120s or 10m")] = None,
    run_id: Annotated[str | None, typer.Option("--run-id", help="rg-run-id header")] = None,
    rate_step: Annotated[float | None, typer.Option("--rate-step")] = None,
    step_every: Annotated[
        float | None, typer.Option("--step-every", help="Seconds per step")
    ] = None,
    max_rate: Annotated[float | None, typer.Option("--max-rate")] = None,
    max_behind: Annotated[float | None, typer.Option("--max-behind", help="Seconds")] = None,
    no_labels: Annotated[bool, typer.Option("--no-labels", help="Send payments only")] = False,
    bootstrap: Bootstrap = "127.0.0.1:9094",
) -> None:
    """Send a run's payments to payments.inbound.v1 as pacs.008, in event-time order."""
    if rate_step is not None and speed != "max":
        raise typer.BadParameter("--rate-step needs --speed max", param_hint="--rate-step")
    result = replay(
        load_run(run),
        bootstrap,
        speed=None if speed == "max" else float(speed),
        rate=rate,
        from_day=from_day,
        to_day=to_day,
        validate_fraction=validate_fraction,
        duration_s=_seconds(duration),
        run_id=run_id,
        rate_step=rate_step,
        step_s=step_every,
        max_rate=max_rate,
        max_behind_s=max_behind,
        labels=not no_labels,
    )
    typer.echo(json.dumps(result))
    if result["errors"]:
        raise typer.Exit(1)


def _seconds(text: str | None) -> float | None:
    """'90', '120s' or '10m' as seconds."""
    if text is None:
        return None
    return float(text[:-1]) * 60 if text.endswith("m") else float(text.removesuffix("s"))


@sim_app.command("inject")
def inject_cmd(
    run: RunDir,
    duplicates: Annotated[int, typer.Option(min=0)] = 0,
    malformed: Annotated[int, typer.Option(min=0)] = 0,
    bootstrap: Bootstrap = "127.0.0.1:9094",
) -> None:
    """Re-send the run's first DUPLICATES payments and send MALFORMED invalid messages."""
    result = inject(load_run(run), bootstrap, duplicates, malformed)
    typer.echo(json.dumps(result))
    if result["errors"]:
        raise typer.Exit(1)


@sim_app.command("tail")
def tail_cmd(
    topic: str = "payments.decisions.v1",
    max_records: Annotated[int | None, typer.Option("--max")] = None,
    from_beginning: Annotated[bool, typer.Option("--from-beginning")] = False,
    bootstrap: Bootstrap = "127.0.0.1:9094",
) -> None:
    """Print decisions as they arrive."""
    tail(bootstrap, topic, max_records, from_beginning)


@load_app.command("collect")
def collect_cmd(
    run_id: Annotated[str, typer.Option("--run-id")],
    expect: Annotated[int | None, typer.Option(help="Distinct UETRs to wait for")] = None,
    idle: Annotated[float, typer.Option(help="Seconds with no new records before stopping")] = 10,
    timeout: Annotated[float, typer.Option(help="Give up after this many seconds")] = 300,
    bootstrap: Bootstrap = "127.0.0.1:9094",
) -> None:
    """Count decisions, duplicates, losses and DLQ records for one run (no latency)."""
    typer.echo(json.dumps(collect(bootstrap, run_id, expect, idle, timeout), indent=2))


@load_app.command("run")
def run_cmd(
    world: Annotated[Path, typer.Option("--world", exists=True, file_okay=False)],
    profile: Annotated[
        list[str], typer.Option("--profile", help=f"One of {', '.join(bench.PROFILES)}; repeatable")
    ],
    repeat: Annotated[int | None, typer.Option(min=1, help="Runs per profile")] = None,
    from_day: Annotated[int, typer.Option("--from-day", min=1, help="First sim-day")] = 1,
    out: Annotated[Path, typer.Option("--out")] = Path("bench/results"),
    allow_battery: Annotated[
        bool, typer.Option("--allow-battery", help="Run on battery, for runs you won't log")
    ] = False,
    bootstrap: Bootstrap = "127.0.0.1:9094",
) -> None:
    """Run load profiles on one day cursor and write a results file per profile (synthetic data)."""
    unknown = [name for name in profile if name not in bench.PROFILES]
    if unknown:
        raise typer.BadParameter(
            f"{unknown[0]} isn't one of {', '.join(bench.PROFILES)}", param_hint="--profile"
        )
    chosen = [bench.PROFILES[name] for name in profile]
    if repeat is not None:
        chosen = [replace(p, repeat=repeat) for p in chosen]
    try:
        results = bench.run_bench(
            world,
            chosen,
            from_day=from_day,
            out=out,
            allow_battery=allow_battery,
            bootstrap=bootstrap,
        )
    except bench.Refused as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
    typer.echo(bench.render_table(results))


@load_app.command("summary")
def summary_cmd(
    results: Annotated[Path, typer.Option("--results", exists=True, file_okay=False)] = Path(
        "bench/results"
    ),
    readme: Annotated[Path, typer.Option("--readme", exists=True, dir_okay=False)] = Path(
        "bench/README.md"
    ),
) -> None:
    """Put every profile results file's median run into the README's results table."""
    loaded = [json.loads(p.read_text()) for p in sorted(results.glob("*.json"))]
    # Latency-sweep files hold rows, not runs; ADR-010 tables them.
    table = bench.render_table([result for result in loaded if "runs" in result])
    bench.update_readme(readme, table)
    typer.echo(table)


@load_app.command("hwinfo")
def hwinfo_cmd() -> None:
    """Print what a results file records about this machine: no hostname, user or serial."""
    typer.echo(json.dumps(hwinfo(), indent=2))


@sim_app.command("report")
def report_cmd(
    run: RunDir,
    strict: Annotated[bool, typer.Option(help="Exit 1 if any check is outside 20%")] = False,
    open_page: Annotated[bool, typer.Option("--open", help="Open report.html when done")] = False,
) -> None:
    """Write report.html and report.json into the run folder (synthetic data report)."""
    report = build_report(run)
    render(report, run)
    for check in report["checks"]:
        status = "ok  " if check["within_20pct"] else "FAIL"
        typer.echo(
            f"{status} {check['name']}: configured {check['configured']}, "
            f"observed {check['observed']}"
        )
    typer.echo(f"wrote {run / 'report.html'}")
    if open_page:
        typer.launch(str(run / "report.html"))
    if strict and not all(c["within_20pct"] for c in report["checks"]):
        raise typer.Exit(1)
