"""rg-monitor: the daily monitoring job. All data is synthetic."""

import logging

import typer
from sqlalchemy.orm import Session

from rg_common.inventory import ModelVersion, make_engine
from rg_monitor.daily import close_day
from rg_monitor.service import serve
from rg_monitor.settings import MonitorSettings

app = typer.Typer(help=__doc__, no_args_is_help=True)


@app.command("serve")
def serve_cmd() -> None:
    """Consume the payment topics into the Postgres logs; metrics on port 9102."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    serve(MonitorSettings())  # type: ignore[call-arg]


@app.command("close-day")
def close_day_cmd(
    sim_day: int = typer.Argument(..., help="The closed sim day to monitor."),
    live_start_day: int = typer.Option(85, help="Days before this are logged, not monitored."),
) -> None:
    """Monitor one closed sim day: runs, findings and retrain requests. Synthetic data."""
    engine = make_engine(MonitorSettings().database_url)  # type: ignore[call-arg]
    with Session(engine) as session:
        runs = close_day(session, sim_day, live_start_day=live_start_day)
        session.commit()
        for run in runs:
            m = run.metrics
            psi = "NA" if m["score_psi"] is None else f"{m['score_psi']:.3f}"
            version = session.get_one(ModelVersion, run.version_id).version
            typer.echo(
                f"sim day {sim_day} v{version} {run.mode.value}: volume {m['volume']}, "
                f"score PSI {psi}, {len(run.breaches)} breach(es)"
                + (", partial" if m.get("partial") else "")
            )
        if not runs:
            typer.echo(f"sim day {sim_day}: no runs")
    engine.dispose()
