"""rg-wb: the model-risk workbench. All data is synthetic."""

import typer

from rg_common.settings import Settings
from rg_wb import db as wb_db

app = typer.Typer(help="Railguard model-risk workbench. All data is synthetic.")
db_app = typer.Typer(help="Inventory database.")
app.add_typer(db_app, name="db")


@app.callback()
def _wb() -> None:
    """Railguard model-risk workbench. All data is synthetic."""


@db_app.command("upgrade")
def upgrade_cmd() -> None:
    """Migrate the inventory database to the latest revision."""
    wb_db.upgrade(Settings().database_url)  # type: ignore[call-arg]
