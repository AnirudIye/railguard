"""Regenerate contracts/samples/pacs008/*.xml, expected.json and contracts/samples/amounts.jsonl.

Run from the repo root: uv run python scripts/make-golden-samples.py
Valid samples are rendered by rg_common.pacs008; each invalid sample breaks a valid one in
exactly one way. "xsd_valid" says whether the base XSD alone accepts it (decision D1 in the
M1 plan: these rejections happen outside the XSD). Synthetic data only.
"""

import json
from pathlib import Path

from rg_common.contracts import CONTRACTS_DIR
from rg_common.models import PaymentEvent
from rg_common.pacs008 import render_pacs008

OUT = CONTRACTS_DIR / "samples" / "pacs008"


def event(n: int, **fields: object) -> PaymentEvent:
    base: dict[str, object] = {
        "msg_id": f"RGSIM-20270104-{n:08d}",
        "end_to_end_id": f"E2E-{n:010d}",
        "instr_id": f"INSTR-{n:010d}",
        "tx_id": f"TX-{n:010d}",
        "currency": "CAD",
        "remittance_text": None,
    }
    return PaymentEvent.model_validate(base | fields)


VALID = {
    "valid-01.xml": event(
        1,
        uetr="8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f",
        created_at="2027-01-04T08:15:02.120Z",
        amount_cents=125_000,
        debtor_account="CA-905-000000012345",
        debtor_agent="905",
        debtor_name="SIM PERSON 12345",
        creditor_account="CA-911-000000067890",
        creditor_agent="911",
        creditor_name="SIM PERSON 67890",
        remittance_text="INVOICE 4471",
    ),
    "valid-02.xml": event(  # smallest amount, same institution, no remittance, run start
        2,
        uetr="3c6b1d2e-9f4a-4b7c-8d1e-2f3a4b5c6d7e",
        created_at="2027-01-04T00:00:00.000Z",
        amount_cents=1,
        debtor_account="CA-901-000000000001",
        debtor_agent="901",
        debtor_name="SIM PERSON 1",
        creditor_account="CA-901-000000000002",
        creditor_agent="901",
        creditor_name="SIM PERSON 2",
    ),
    "valid-03.xml": event(  # $12,500.00: R005 holds it when no model is loaded
        3,
        uetr="0f1e2d3c-4b5a-4968-8776-655443322110",
        created_at="2027-01-04T19:45:10.001Z",
        amount_cents=1_250_000,
        debtor_account="CA-903-000000000303",
        debtor_agent="903",
        debtor_name="SIM PERSON 303",
        creditor_account="CA-915-000000001515",
        creditor_agent="915",
        creditor_name="SIM PERSON 1515",
        remittance_text="DEPOSIT",
    ),
    "valid-04.xml": event(  # odd cents, text that needs XML escaping, last ms of a day
        4,
        uetr="c0ffee00-1234-4abc-9def-0123456789ab",
        created_at="2027-01-05T23:59:59.999Z",
        amount_cents=3_705,
        debtor_account="CA-907-000000000707",
        debtor_agent="907",
        debtor_name="SIM PERSON 707",
        creditor_account="CA-909-000000000909",
        creditor_agent="909",
        creditor_name="SIM PERSON 909",
        remittance_text="RENT & UTILITIES <MARCH>",
    ),
    "valid-05.xml": event(  # longest ids and remittance text the schema allows
        5,
        msg_id="M" * 35,
        end_to_end_id="E" * 35,
        instr_id="I" * 35,
        tx_id="T" * 35,
        uetr="deadbeef-0000-4000-a000-000000000005",
        created_at="2027-01-04T12:00:00.500Z",
        amount_cents=9_999_999,
        debtor_account="CA-910-000000001010",
        debtor_agent="910",
        debtor_name="SIM PERSON 1010",
        creditor_account="CA-912-000000001212",
        creditor_agent="912",
        creditor_name="SIM PERSON 1212",
        remittance_text="R" * 140,
    ),
}
DUPLICATE = VALID["valid-01.xml"].model_copy(
    update={
        "msg_id": "RGSIM-20270104-00000099",
        "end_to_end_id": "E2E-0000000099",
        "instr_id": "INSTR-0000000099",
        "tx_id": "TX-0000000099",
        "created_at": "2027-01-04T08:15:03.500Z",
    }
)

BASE = render_pacs008(VALID["valid-01.xml"])
UETR = VALID["valid-01.xml"].uetr
DOCTYPE_ENTITY = b'<!DOCTYPE Document [<!ENTITY x SYSTEM "file:///etc/passwd">]>\n'
LAUGHS = (
    b'<!DOCTYPE Document [<!ENTITY a "lol"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
    b'<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;"><!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;">]>\n'
)


def swap(old: bytes, new: bytes, source: bytes = BASE) -> bytes:
    assert source.count(old) == 1, old
    return source.replace(old, new)


def after_declaration(extra: bytes, source: bytes = BASE) -> bytes:
    declaration, rest = source.split(b"\n", 1)
    return declaration + b"\n" + extra + rest


INVALID: dict[str, tuple[bytes, str, bool]] = {
    "invalid-xsd-unknown-element.xml": (
        swap(b"<ChrgBr>SLEV</ChrgBr>", b"<ChrgBr>SLEV</ChrgBr><Foo>bar</Foo>"),
        "XSD_INVALID",
        False,
    ),
    "invalid-wrong-namespace.xml": (
        swap(b"pacs.008.001.08", b"pacs.008.001.10"),
        "XSD_INVALID",
        False,
    ),
    "invalid-negative-amount.xml": (swap(b">1250.00<", b">-1250.00<"), "XSD_INVALID", False),
    "invalid-truncated.xml": (BASE[: len(BASE) // 2], "PARSE_ERROR", False),
    "invalid-not-utf8.xml": (
        swap(b"SIM PERSON 12345", b"SIM PERSON \xc3\x28"),
        "PARSE_ERROR",
        False,
    ),
    "invalid-doctype-entity.xml": (
        after_declaration(DOCTYPE_ENTITY, swap(b"INVOICE 4471", b"&x;")),
        "PARSE_ERROR",
        False,
    ),
    "invalid-billion-laughs.xml": (
        after_declaration(LAUGHS, swap(b"INVOICE 4471", b"&d;")),
        "PARSE_ERROR",
        False,
    ),
    "invalid-nboftxs-2.xml": (
        swap(b"<NbOfTxs>1</NbOfTxs>", b"<NbOfTxs>2</NbOfTxs>"),
        "PARSE_ERROR",
        True,
    ),
    "invalid-amount-3-decimals.xml": (swap(b">1250.00<", b">1250.001<"), "PARSE_ERROR", True),
    "invalid-amount-zero.xml": (swap(b">1250.00<", b">0.00<"), "PARSE_ERROR", True),
    "invalid-amount-overflow.xml": (
        swap(b">1250.00<", b">999999999999999999<"),
        "PARSE_ERROR",
        True,
    ),
    "invalid-before-1970.xml": (  # .NET's default date; Kafka refuses a negative timestamp
        swap(b"2027-01-04T08:15:02.120Z", b"0001-01-01T00:00:00Z"),
        "PARSE_ERROR",
        True,
    ),
    "invalid-after-9999.xml": (  # in UTC it's the year 10000, which decision.v1 can't hold
        swap(b"2027-01-04T08:15:02.120Z", b"9999-12-31T23:59:59-14:00"),
        "PARSE_ERROR",
        True,
    ),
    "invalid-missing-uetr.xml": (
        swap(f"<UETR>{UETR}</UETR>".encode(), b""),
        "MISSING_UETR",
        True,
    ),
    "invalid-uetr-uppercase.xml": (
        swap(UETR.encode(), UETR.upper().encode()),
        "BAD_UETR_FORMAT",
        False,
    ),
    "invalid-uetr-not-v4.xml": (
        swap(UETR.encode(), UETR.replace("-4c9a-", "-1c9a-").encode()),
        "BAD_UETR_FORMAT",
        False,
    ),
    "invalid-currency-usd.xml": (swap(b'Ccy="CAD"', b'Ccy="USD"'), "UNSUPPORTED_CURRENCY", True),
}

AMOUNTS = [
    {"text": "1", "cents": 100, "canonical": "1.00"},
    {"text": "1.5", "cents": 150, "canonical": "1.50"},
    {"text": "1.50", "cents": 150, "canonical": "1.50"},
    {"text": "0.01", "cents": 1, "canonical": "0.01"},
    {"text": " 1.00 ", "cents": 100, "canonical": "1.00"},
    {"text": "1250.00", "cents": 125000, "canonical": "1250.00"},
    {"text": "99999.99", "cents": 9999999, "canonical": "99999.99"},
    {
        "text": "92233720368547758.07",
        "cents": 9223372036854775807,
        "canonical": "92233720368547758.07",
    },
    {"text": "92233720368547758.08", "error_code": "PARSE_ERROR"},
    {"text": "999999999999999999", "error_code": "PARSE_ERROR"},
    {"text": "1.234", "error_code": "PARSE_ERROR"},
    {"text": "1.000", "error_code": "PARSE_ERROR"},
    {"text": "0.00", "error_code": "PARSE_ERROR"},
    {"text": "0", "error_code": "PARSE_ERROR"},
    {"text": "+1.00", "error_code": "PARSE_ERROR"},
    {"text": "1.", "error_code": "PARSE_ERROR"},
    {"text": ".50", "error_code": "PARSE_ERROR"},
    {"text": "1e3", "error_code": "PARSE_ERROR"},
    {"text": "-1.00", "error_code": "XSD_INVALID"},
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    expected: dict[str, dict[str, object]] = {}
    for name, ev in VALID.items():
        (OUT / name).write_bytes(render_pacs008(ev))
        expected[name] = {"outcome": "OK", "payment_event": ev.model_dump(mode="json")}
    (OUT / "duplicate-uetr-of-valid-01.xml").write_bytes(render_pacs008(DUPLICATE))
    expected["duplicate-uetr-of-valid-01.xml"] = {
        "outcome": "OK",
        "payment_event": DUPLICATE.model_dump(mode="json"),
        "duplicate_of": "valid-01.xml",
    }
    for name, (xml, code, xsd_valid) in INVALID.items():
        (OUT / name).write_bytes(xml)
        expected[name] = {"outcome": "DLQ", "error_code": code, "xsd_valid": xsd_valid}
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2, sort_keys=True) + "\n")
    lines = "".join(json.dumps(row) + "\n" for row in AMOUNTS)
    (CONTRACTS_DIR / "samples" / "amounts.jsonl").write_text(lines)
    print(f"wrote {len(expected)} pacs.008 samples and {len(AMOUNTS)} amount rows to {Path(OUT)}")


if __name__ == "__main__":
    main()
