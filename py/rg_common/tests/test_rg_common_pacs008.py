"""pacs.008 writer and the golden XML samples shared with the Java scorer (spec 6.4, 13.1)."""

import json
from typing import Any

import pytest

from rg_common.contracts import CONTRACTS_DIR
from rg_common.models import PaymentEvent
from rg_common.pacs008 import format_amount, render_pacs008, xsd_validate

SAMPLES = CONTRACTS_DIR / "samples" / "pacs008"
EXPECTED: dict[str, dict[str, Any]] = json.loads((SAMPLES / "expected.json").read_text())
AMOUNTS = [
    json.loads(line)
    for line in (CONTRACTS_DIR / "samples" / "amounts.jsonl").read_text().splitlines()
    if line.strip()
]
OK = sorted(name for name, e in EXPECTED.items() if e["outcome"] == "OK")
DLQ = sorted(name for name, e in EXPECTED.items() if e["outcome"] == "DLQ")


def test_sample_set_covers_spec_minimums() -> None:
    codes = {EXPECTED[name]["error_code"] for name in DLQ}
    assert len([n for n in OK if "duplicate_of" not in EXPECTED[n]]) >= 5
    assert len(DLQ) >= 10
    assert codes == {
        "XSD_INVALID",
        "PARSE_ERROR",
        "UNSUPPORTED_CURRENCY",
        "MISSING_UETR",
        "BAD_UETR_FORMAT",
    }
    assert any("duplicate_of" in EXPECTED[n] for n in OK)
    assert sorted(p.name for p in SAMPLES.glob("*.xml")) == sorted(EXPECTED)


@pytest.mark.parametrize("row", [r for r in AMOUNTS if "cents" in r], ids=lambda r: r["text"])
def test_format_amount_matches_shared_table(row: dict[str, Any]) -> None:
    assert format_amount(row["cents"]) == row["canonical"]


@pytest.mark.parametrize("cents", [0, -1])
def test_format_amount_refuses_non_positive(cents: int) -> None:
    with pytest.raises(ValueError):
        format_amount(cents)


@pytest.mark.parametrize("name", OK)
def test_rendered_ok_samples_are_byte_identical(name: str) -> None:
    event = PaymentEvent.model_validate(EXPECTED[name]["payment_event"])
    assert render_pacs008(event) == (SAMPLES / name).read_bytes()


@pytest.mark.parametrize("name", OK)
def test_ok_samples_pass_xsd(name: str) -> None:
    assert xsd_validate((SAMPLES / name).read_bytes()) == []


@pytest.mark.parametrize("name", DLQ)
def test_dlq_samples_pass_xsd_only_when_rejected_beyond_it(name: str) -> None:
    errors = xsd_validate((SAMPLES / name).read_bytes())
    assert (errors == []) is EXPECTED[name]["xsd_valid"], errors


def test_parser_never_resolves_entities() -> None:
    xml = (SAMPLES / "invalid-doctype-entity.xml").read_bytes()
    errors = xsd_validate(xml)
    assert errors
    assert not any("root:" in e for e in errors)
