"""Kontoauszüge nach ISO 20022 lesen: CAMT.052 (Umsatzbericht) und CAMT.053 (Auszug), jede
Schema-Version (001.02 … 001.13). Ohne Datenbank, damit es sich ohne App testen lässt.

Jedes `<Ntry>` wird eine Buchung. Bei Sammelbuchungen mit mehreren `<TxDtls>` gilt die
Gegenseite der ersten, die Verwendungszwecke aller werden verbunden. Beträge mit Vorzeichen:
Eingang positiv, Ausgang negativ. Übertragen aus dem Dolibarr-Modul AuVo Bankimport.
"""

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .matching import normalize_iban

MAX_BYTES = 10 * 1024 * 1024


class CamtError(ValueError):
    """Datei ist kein lesbarer Kontoauszug; Text auf Deutsch."""


@dataclass(frozen=True)
class Entry:
    booking_date: date | None
    value_date: date | None
    amount: Decimal  # Eingang positiv, Ausgang negativ
    currency: str
    status: str  # BOOK, PDNG (vorgemerkt), INFO
    end_to_end: str
    mandate_id: str
    counterparty_name: str
    counterparty_iban: str
    remittance: str
    info: str


@dataclass(frozen=True)
class Statement:
    type: str  # "052" | "053"
    version: str
    iban: str
    currency: str
    owner: str
    # gebuchter Schlussstand (CLBD) des letzten Berichts: (Betrag, Datum)
    closing_balance: tuple[Decimal, date] | None
    entries: list[Entry] = field(default_factory=list)


_SPACE = re.compile(r"\s+")
_AMOUNT = re.compile(r"^\d+(?:\.\d+)?$")
_NAMESPACE = re.compile(r"camt\.(052|053)\.001\.(\d+)")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(el: ET.Element | None, name: str) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) == name] if el is not None else []


def _find(el: ET.Element | None, path: str) -> ET.Element | None:
    """Erstes Element entlang `A/B/C` (Namen ohne Namensraum)."""
    for step in path.split("/"):
        found = _children(el, step)
        if not found:
            return None
        el = found[0]
    return el


def _findall(el: ET.Element | None, path: str) -> list[ET.Element]:
    *head, last = path.split("/")
    parents = [el] if el is not None else []
    for step in head:
        parents = [c for p in parents for c in _children(p, step)]
    return [c for p in parents for c in _children(p, last)]


def _text(el: ET.Element | None) -> str:
    if el is None:
        return ""
    return _SPACE.sub(" ", "".join(el.itertext())).strip()


def _str(el: ET.Element | None, path: str) -> str:
    return _text(_find(el, path))


def _amount(value: str) -> Decimal | None:
    value = value.strip()
    return Decimal(value).quantize(Decimal("0.01")) if _AMOUNT.match(value) else None


def _date(value: str) -> date | None:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", value.strip())
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def _safe_bytes(data: bytes) -> None:
    if not data or len(data) > MAX_BYTES:
        raise CamtError("Datei ist leer oder größer als 10 MB")
    # Ein Kontoauszug braucht keine DTD: das schließt XXE und Entity-Expansion aus.
    # UTF-16/32 werden abgelehnt, damit die Prüfung nicht umgangen werden kann.
    if data.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00")) or b"\x00" in data[:4096]:
        raise CamtError("Datei ist kein Kontoauszug im Format CAMT.052 oder CAMT.053")
    head = data.upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise CamtError("Datei ist kein Kontoauszug im Format CAMT.052 oder CAMT.053")


def parse(data: bytes) -> Statement:
    """CAMT.052 oder CAMT.053 lesen. CamtError mit deutschem Text, wenn das nicht geht."""
    _safe_bytes(data)
    not_camt = CamtError("Datei ist kein Kontoauszug im Format CAMT.052 oder CAMT.053")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise not_camt from exc
    m = _NAMESPACE.search(root.tag)
    if not m or _local(root.tag) != "Document":
        raise not_camt
    kind, version = m[1], m[2]
    reports = _findall(root, "BkToCstmrAcctRpt/Rpt" if kind == "052" else "BkToCstmrStmt/Stmt")
    if not reports:
        raise not_camt

    iban = currency = owner = ""
    closing: tuple[Decimal, date] | None = None
    entries: list[Entry] = []
    for report in reports:
        report_iban = normalize_iban(_str(report, "Acct/Id/IBAN"))
        if not iban:
            iban = report_iban
            currency = _str(report, "Acct/Ccy")
            owner = _str(report, "Acct/Ownr/Nm")
        elif report_iban != iban:
            raise CamtError("Die Datei enthält mehrere Konten; bitte je Konto einzeln einlesen")
        for bal in _children(report, "Bal"):
            if _str(bal, "Tp/CdOrPrtry/Cd").upper() != "CLBD":
                continue
            value = _amount(_str(bal, "Amt"))
            on = _date(_str(bal, "Dt/Dt") or _str(bal, "Dt/DtTm"))
            if value is not None and on is not None:
                if _str(bal, "CdtDbtInd").upper() == "DBIT":
                    value = -value
                if closing is None or on >= closing[1]:
                    closing = (value, on)
        for ntry in _children(report, "Ntry"):
            entry = _entry(ntry, currency)
            if entry is not None:
                entries.append(entry)
    if not iban:
        raise CamtError("Die Datei nennt keine IBAN des Kontos")
    return Statement(
        type=kind,
        version=version,
        iban=iban,
        currency=currency,
        owner=owner,
        closing_balance=closing,
        entries=entries,
    )


def _entry(ntry: ET.Element, currency: str) -> Entry | None:
    amount_el = _find(ntry, "Amt")
    amount = _amount(_text(amount_el))
    if amount is None:
        return None
    debit = _str(ntry, "CdtDbtInd").upper() == "DBIT"
    # Rückbuchung kehrt die Richtung der ursprünglichen Buchung um
    if _str(ntry, "RvslInd").lower() == "true":
        debit = not debit
    status = (_str(ntry, "Sts/Cd") or _str(ntry, "Sts")).upper() or "BOOK"

    txs = _findall(ntry, "NtryDtls/TxDtls")
    first = txs[0] if txs else None
    remittance: list[str] = []
    for tx in txs:
        remittance += [t for t in (_text(u) for u in _findall(tx, "RmtInf/Ustrd")) if t]
        structured = _str(tx, "RmtInf/Strd/CdtrRefInf/Ref")
        if structured:
            remittance.append(structured)
    # Gegenseite: bei Ausgang der Empfänger, bei Eingang der Zahler
    party = "Cdtr" if debit else "Dbtr"
    name = counter_iban = end_to_end = mandate = ""
    if first is not None:
        # seit 001.08 steht der Name in <Pty>, vorher direkt
        name = _str(first, f"RltdPties/{party}/Pty/Nm") or _str(first, f"RltdPties/{party}/Nm")
        ultimate = _str(first, f"RltdPties/Ultmt{party}/Pty/Nm") or _str(
            first, f"RltdPties/Ultmt{party}/Nm"
        )
        name = name or ultimate
        counter_iban = normalize_iban(_str(first, f"RltdPties/{party}Acct/Id/IBAN"))
        end_to_end = _str(first, "Refs/EndToEndId")
        if end_to_end.upper() == "NOTPROVIDED":
            end_to_end = ""
        mandate = _str(first, "Refs/MndtId")
    return Entry(
        booking_date=_date(_str(ntry, "BookgDt/Dt") or _str(ntry, "BookgDt/DtTm")),
        value_date=_date(_str(ntry, "ValDt/Dt") or _str(ntry, "ValDt/DtTm")),
        amount=-amount if debit else amount,
        currency=(amount_el.get("Ccy") if amount_el is not None else "") or currency,
        status=status,
        end_to_end=end_to_end,
        mandate_id=mandate,
        counterparty_name=name,
        counterparty_iban=counter_iban,
        remittance=" ".join(remittance).strip(),
        info=_str(ntry, "AddtlNtryInf"),
    )


# ---------- Prüfsumme ----------


def entry_hash(salt: str, account_iban: str, entry: Entry, occurrence: int = 0) -> str:
    """Prüfsumme einer Buchung, gleich in CAMT.052 und CAMT.053 desselben Tages: Konto,
    Buchungstag, Betrag, Gegenkonto, Ende-zu-Ende-Referenz und Verwendungszweck. Bankinterne
    Referenzen bleiben außen vor (sie unterscheiden sich zwischen den Formaten). Mit dem
    Zufallswert des Kontos (`salt`), damit niemand eine vermutete private Buchung durch
    Ausprobieren bestätigen kann, ohne diesen Wert zu kennen."""
    parts = [
        salt,
        normalize_iban(account_iban),
        entry.booking_date.isoformat() if entry.booking_date else "",
        f"{entry.amount:.2f}",
        normalize_iban(entry.counterparty_iban),
        entry.end_to_end,
        _SPACE.sub(" ", entry.remittance.strip()).lower(),
    ]
    if occurrence:
        parts.append(f"#{occurrence}")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def entry_hashes(salt: str, account_iban: str, entries: list[Entry]) -> list[str]:
    """Prüfsummen aller Buchungen einer Datei; gleiche Buchungen am selben Tag (z. B. zwei
    gleiche Kartenzahlungen) werden durchnummeriert und bleiben zwei."""
    seen: dict[str, int] = {}
    out = []
    for entry in entries:
        base = entry_hash(salt, account_iban, entry)
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(entry_hash(salt, account_iban, entry, n) if n else base)
    return out
