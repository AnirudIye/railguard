"""Locations of the shared contracts in the repo's contracts/ folder (the only copy)."""

import json
from pathlib import Path
from typing import Any

CONTRACTS_DIR = Path(__file__).resolve().parents[4] / "contracts"
PACS008_XSD = CONTRACTS_DIR / "iso20022" / "pacs.008.001.08.xsd"


def load_schema(name: str) -> dict[str, Any]:
    """Load contracts/schemas/<name>.v1.schema.json, e.g. name="payment_event"."""
    schema: dict[str, Any] = json.loads(
        (CONTRACTS_DIR / "schemas" / f"{name}.v1.schema.json").read_text()
    )
    return schema
