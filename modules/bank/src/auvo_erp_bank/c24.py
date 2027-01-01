"""Umsätze einer C24-Karte als CSV lesen (Export „Transaktionen“, seit 0.44). Ohne Datenbank,
damit es sich ohne App testen lässt.

Aufbau: UTF-8 mit BOM, Komma als Trenner, Kopfzeile mit „Transaktionstyp“, „Buchungsdatum“,
„Karteneinsatz“, „Betrag“ („-12,34 €“), „Zahlungsempfänger“, „IBAN“, „BIC“,
„Verwendungszweck“, „Beschreibung“, „Kontonummer“, „Kontoname“, „Kategorie“, „Unterkategorie“
und „Bargeldabhebung“ (die Datenzeilen haben oft eine Spalte weniger). Die Kontonummer sind die
letzten zehn Stellen der IBAN der Karte; darüber findet sich das Konto. Kategorien von C24
werden nicht übernommen.

Eine Transaktionsnummer gibt es nicht: Die Prüfsumme kommt aus Buchungstag, Zeitpunkt des
Karteneinsatzes, Betrag, Gegenseite und Text, gleiche Zeilen einer Datei werden mitgezählt.
"""

import csv
import hashlib
import io
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .camt import Entry
from .paypal import _amount, _date, _text

NOT_C24 = "Datei ist keine C24-Umsatzliste (CSV)"

COLUMNS = {
    "type": "Transaktionstyp",
    "date": "Buchungsdatum",
    "card_time": "Karteneinsatz",
    "amount": "Betrag",
    "name": "Zahlungsempfänger",
    "iban": "IBAN",
    "purpose": "Verwendungszweck",
    "description": "Beschreibung",
    "account": "Kontonummer",
}
REQUIRED = ("type", "date", "amount", "account")


class C24Error(ValueError):
    """Datei ist keine lesbare C24-CSV; Text auf Deutsch."""


@dataclass(frozen=True)
class Row:
    entry: Entry
    ref: str  # Kennung der Zeile für die Prüfsumme


@dataclass(frozen=True)
class Report:
    account_number: str  # Kontonummer laut Datei (letzte zehn Stellen der IBAN)
    rows: list[Row] = field(default_factory=list)
    other: int = 0  # Zeilen ohne Datum oder Betrag


def _header(data: bytes) -> list[str]:
    text = data[:4096].decode("utf-8-sig", errors="replace")
    first = text.splitlines()[0] if text else ""
    return [h.strip().strip("﻿") for h in next(csv.reader([first]), [])]


def looks_like(data: bytes) -> bool:
    """CSV mit den Spalten der C24-Umsatzliste."""
    header = _header(data)
    return all(COLUMNS[key] in header for key in REQUIRED)


def parse(data: bytes) -> Report:
    """C24-CSV lesen. C24Error mit deutschem Text, wenn das nicht geht."""
    try:
        text = _text(data)
    except ValueError as exc:
        raise C24Error(NOT_C24 if "PayPal" in str(exc) else str(exc)) from exc
    reader = csv.reader(io.StringIO(text))
    header = [h.strip().strip("﻿") for h in next(reader, [])]
    if not all(COLUMNS[key] in header for key in REQUIRED):
        raise C24Error(NOT_C24)
    index = {key: header.index(name) for key, name in COLUMNS.items() if name in header}

    def get(row: list[str], key: str) -> str:
        i = index.get(key)
        return row[i].strip() if i is not None and i < len(row) else ""

    numbers: set[str] = set()
    rows: list[Row] = []
    seen: dict[str, int] = {}
    other = 0
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        number = get(row, "account")
        if number:
            numbers.add(number)
        on: date | None = _date(get(row, "date"))
        amount: Decimal | None = _amount(get(row, "amount").replace("€", ""))
        if on is None or amount is None:
            other += 1
            continue
        kind, card_time = get(row, "type"), get(row, "card_time")
        name, iban = get(row, "name"), get(row, "iban").replace(" ", "").upper()
        purpose, description = get(row, "purpose"), get(row, "description")
        key = "|".join((on.isoformat(), card_time, str(amount), name, iban, purpose, description))
        seen[key] = seen.get(key, 0) + 1
        remittance = " · ".join(t for t in (purpose, description) if t)
        rows.append(
            Row(
                entry=Entry(
                    booking_date=on,
                    value_date=on,
                    amount=amount,
                    currency="EUR",
                    status="BOOK",
                    end_to_end="",
                    mandate_id="",
                    counterparty_name=name,
                    counterparty_iban=iban,
                    remittance=remittance,
                    info=f"{kind} {card_time}".strip() if card_time else kind,
                ),
                ref=f"{key}|{seen[key]}",
            )
        )
    if len(numbers) != 1:
        raise C24Error(
            "Die Datei enthält keine Kontonummer"
            if not numbers
            else "Die Datei enthält Umsätze mehrerer Konten"
        )
    return Report(account_number=numbers.pop(), rows=rows, other=other)


def row_hash(salt: str, ref: str) -> str:
    """Prüfsumme einer Kartenbuchung (mit dem Zufallswert des Kontos, wie bei CAMT)."""
    return hashlib.sha256(f"{salt}|c24|{ref}".encode()).hexdigest()
