"""rg-monitor: the daily monitoring job. All data is synthetic."""

import logging

import typer

from rg_monitor.service import serve
from rg_monitor.settings import MonitorSettings

app = typer.Typer(help=__doc__, no_args_is_help=True)


@app.callback()
def _monitor() -> None:
    """Keeps serve a subcommand while it is the only one."""


@app.command("serve")
def serve_cmd() -> None:
    """Consume the payment topics into the Postgres logs; metrics on port 9102."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    serve(MonitorSettings())  # type: ignore[call-arg]
