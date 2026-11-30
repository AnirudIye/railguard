"""pacs.008.001.08 writer and XSD check (spec 6.4), following the RTR usage guide (ADR-008).

Parsing is locked down: no DTDs, no entity expansion, no network (threat model, spec 12.6).
"""

from functools import cache

from lxml import etree
from lxml.builder import ElementMaker

from rg_common.contracts import PACS008_XSD
from rg_common.models import PaymentEvent

NAMESPACE = "urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08"
LOCAL_INSTRUMENT = "RGSIM"  # fictional RTR service code (the guide makes LclInstrm mandatory)

_E = ElementMaker(namespace=NAMESPACE, nsmap={None: NAMESPACE})
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)


def format_amount(cents: int) -> str:
    """Integer cents as an ISO 20022 decimal with exactly 2 places, e.g. 125000 -> "1250.00"."""
    if cents < 1:
        raise ValueError(f"amount must be at least 1 cent, got {cents}")
    return f"{cents // 100}.{cents % 100:02d}"


def _agent(member_id: str) -> etree._Element:
    return _E.FinInstnId(_E.ClrSysMmbId(_E.MmbId(member_id)))


def _account(account_id: str) -> etree._Element:
    return _E.Id(_E.Othr(_E.Id(account_id)))


def render_pacs008(event: PaymentEvent) -> bytes:
    """One-transaction pacs.008 message for the event, as UTF-8 bytes. Deterministic."""
    tx = _E.CdtTrfTxInf(
        _E.PmtId(
            _E.InstrId(event.instr_id),
            _E.EndToEndId(event.end_to_end_id),
            _E.TxId(event.tx_id),
            _E.UETR(event.uetr),
        ),
        _E.PmtTpInf(_E.LclInstrm(_E.Prtry(LOCAL_INSTRUMENT))),
        _E.IntrBkSttlmAmt(format_amount(event.amount_cents), Ccy=event.currency),
        _E.ChrgBr("SLEV"),
        _E.InstgAgt(_agent(event.debtor_agent)),
        _E.InstdAgt(_agent(event.creditor_agent)),
        _E.Dbtr(_E.Nm(event.debtor_name)),
        _E.DbtrAcct(_account(event.debtor_account)),
        _E.DbtrAgt(_agent(event.debtor_agent)),
        _E.CdtrAgt(_agent(event.creditor_agent)),
        _E.Cdtr(_E.Nm(event.creditor_name)),
        _E.CdtrAcct(_account(event.creditor_account)),
    )
    if event.remittance_text:  # Max140Text has minLength 1, so omit RmtInf when there is none
        tx.append(_E.RmtInf(_E.Ustrd(event.remittance_text)))
    document = _E.Document(
        _E.FIToFICstmrCdtTrf(
            _E.GrpHdr(
                _E.MsgId(event.msg_id),
                _E.CreDtTm(event.created_at),
                _E.NbOfTxs("1"),
                _E.SttlmInf(_E.SttlmMtd("CLRG"), _E.ClrSys(_E.Cd("RTR"))),
            ),
            tx,
        )
    )
    xml: bytes = etree.tostring(document, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    return xml


@cache
def _schema() -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(PACS008_XSD), parser=_PARSER))


def xsd_validate(xml: bytes) -> list[str]:
    """Problems found in the message; an empty list means it is valid against the XSD."""
    try:
        document = etree.fromstring(xml, parser=_PARSER)
    except etree.XMLSyntaxError as e:
        return [f"not well-formed: {e}"]
    if document.getroottree().docinfo.doctype:
        return ["DOCTYPE is not allowed"]
    schema = _schema()
    if schema.validate(document):
        return []
    return [str(error) for error in schema.error_log]
