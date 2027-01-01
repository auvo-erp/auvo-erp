"""SEPA-Überweisungsdatei (pain.001.001.09, seit 0.57) aus vorbereiteten Überweisungen: zum
Hochladen im Onlinebanking („SEPA-Datei“, „Sammelauftrag“), auch für mehrere Lieferanten.

- Auftraggeber: Firmendaten (IBAN, BIC, Kontoinhaber bzw. Firmenname).
- Ein Zahlungsblock mit Einzelbuchung (`BtchBookg` false): Jede Überweisung erscheint einzeln
  im Kontoauszug, damit das Modul Bank sie den Belegen zuordnen kann.
- Ende-zu-Ende-Referenz = ID der vorbereiteten Überweisung (32 Zeichen).
- Texte im SEPA-Zeichensatz der Deutschen Kreditwirtschaft (mit Umlauten und ß).
"""

import re
import secrets
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from .models import PurchaseTransfer

NS = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
TZ = ZoneInfo("Europe/Berlin")
_ALLOWED = re.compile(r"[^A-Za-z0-9 /\-?:().,'+ÄÖÜäöüß]")
_REPLACE = {"&": "+", "…": "...", "_": "-", "–": "-", "—": "-", "„": "'", "“": "'", '"': "'"}


def sepa_text(value: str, max_length: int) -> str:
    """Auf den erlaubten Zeichensatz bringen (Akzente weg, & → +, Rest → Leerzeichen)."""
    for old, new in _REPLACE.items():
        value = value.replace(old, new)
    out = []
    for ch in value:
        if ch in "ÄÖÜäöüß":
            out.append(ch)
            continue
        base = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
        out.append(base or " ")
    text = _ALLOWED.sub(" ", "".join(out))
    return re.sub(r"\s+", " ", text).strip()[:max_length]


def new_msg_id() -> str:
    return f"AUVO-{datetime.now(TZ):%Y%m%d%H%M%S}-{secrets.token_hex(4).upper()}"


def _el(parent: ET.Element, tag: str, text: str | None = None, **attrib: str) -> ET.Element:
    e = ET.SubElement(parent, tag, attrib)
    if text is not None:
        e.text = text
    return e


def _agent(parent: ET.Element, tag: str, bic: str | None, old: bool = False) -> None:
    fin = _el(_el(parent, tag), "FinInstnId")
    if bic:
        _el(fin, "BIC" if old else "BICFI", bic)
    else:
        _el(_el(fin, "Othr"), "Id", "NOTPROVIDED")


def pain001(
    transfers: Sequence[PurchaseTransfer],
    *,
    msg_id: str,
    execution_date: date,
    debtor_name: str,
    debtor_iban: str,
    debtor_bic: str | None,
    created_at: datetime | None = None,
    version: str = "pain.001.001.09",
) -> bytes:
    """pain.001 als UTF-8-XML; ältere Banken nehmen über FinTS nur `pain.001.001.03`."""
    old = version == "pain.001.001.03"
    ns = NS.replace("pain.001.001.09", version)
    total = sum((t.amount for t in transfers), Decimal(0))
    count = str(len(transfers))
    ctrl = f"{total:.2f}"
    name = sepa_text(debtor_name, 70)
    doc = ET.Element("Document", {"xmlns": ns})
    root = _el(doc, "CstmrCdtTrfInitn")
    hdr = _el(root, "GrpHdr")
    _el(hdr, "MsgId", msg_id)
    stamp = (created_at or datetime.now(TZ)).astimezone(TZ).replace(microsecond=0)
    _el(hdr, "CreDtTm", stamp.isoformat())
    _el(hdr, "NbOfTxs", count)
    _el(hdr, "CtrlSum", ctrl)
    _el(_el(hdr, "InitgPty"), "Nm", name)

    pmt = _el(root, "PmtInf")
    _el(pmt, "PmtInfId", f"{msg_id}-1")
    _el(pmt, "PmtMtd", "TRF")
    _el(pmt, "BtchBookg", "false")
    _el(pmt, "NbOfTxs", count)
    _el(pmt, "CtrlSum", ctrl)
    _el(_el(_el(pmt, "PmtTpInf"), "SvcLvl"), "Cd", "SEPA")
    if old:
        _el(pmt, "ReqdExctnDt", execution_date.isoformat())
    else:
        _el(_el(pmt, "ReqdExctnDt"), "Dt", execution_date.isoformat())
    _el(_el(pmt, "Dbtr"), "Nm", name)
    _el(_el(_el(pmt, "DbtrAcct"), "Id"), "IBAN", debtor_iban.replace(" ", "").upper())
    _agent(pmt, "DbtrAgt", (debtor_bic or "").replace(" ", "").upper() or None, old)
    _el(pmt, "ChrgBr", "SLEV")
    for t in transfers:
        tx = _el(pmt, "CdtTrfTxInf")
        _el(_el(tx, "PmtId"), "EndToEndId", t.id.hex)
        _el(_el(tx, "Amt"), "InstdAmt", f"{t.amount:.2f}", Ccy="EUR")
        if t.bic:
            _agent(tx, "CdtrAgt", t.bic.replace(" ", "").upper(), old)
        _el(_el(tx, "Cdtr"), "Nm", sepa_text(t.recipient, 70))
        _el(_el(_el(tx, "CdtrAcct"), "Id"), "IBAN", t.iban.replace(" ", "").upper())
        _el(_el(tx, "RmtInf"), "Ustrd", sepa_text(t.reference, 140))
    ET.indent(doc)
    return ET.tostring(doc, encoding="UTF-8", xml_declaration=True)
