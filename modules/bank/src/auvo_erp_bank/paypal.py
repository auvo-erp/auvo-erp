"""PayPal-Aktivitäten als CSV lesen (Bericht „Aktivitäten herunterladen“, seit 0.5). Ohne
Datenbank, damit es sich ohne App testen lässt.

Jede Zeile mit Status „Abgeschlossen“ und Wirkung auf das Guthaben wird eine Buchung über den
Bruttobetrag; eine Gebühr wird eine zweite Buchung (Gebühr mit Vorzeichen, meist negativ).
Vorgemerkte, einbehaltene und reine Hinweiszeilen („Memo“) zählen nicht. Spaltennamen auf
Deutsch oder Englisch; Beträge mit Dezimalkomma oder -punkt. Der Transaktionscode macht die
Prüfsumme, damit überlappende Zeiträume keine Doppelten ergeben.
"""

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from .camt import MAX_BYTES, Entry

NOT_PAYPAL = "Datei ist keine PayPal-Aktivitätsliste (CSV)"

# Spalte → mögliche Überschriften (Deutsch, Englisch)
COLUMNS = {
    "date": ("Datum", "Date"),
    "time": ("Uhrzeit", "Time"),
    "name": ("Name",),
    "type": ("Typ", "Type"),
    "status": ("Status",),
    "currency": ("Währung", "Currency"),
    "gross": ("Brutto", "Gross"),
    "fee": ("Gebühr", "Fee"),
    "from": ("Absender E-Mail-Adresse", "From Email Address"),
    "to": ("Empfänger E-Mail-Adresse", "To Email Address"),
    "code": ("Transaktionscode", "Transaction ID"),
    "item": ("Artikelbezeichnung", "Item Title"),
    "invoice": ("Rechnungsnummer", "Invoice Number"),
    "balance": ("Guthaben", "Balance"),
    "subject": ("Betreff", "Subject"),
    "note": ("Hinweis", "Note"),
    "impact": ("Auswirkung auf Guthaben", "Balance Impact"),
}
REQUIRED = ("date", "type", "status", "currency", "gross", "code")

COMPLETED = {"abgeschlossen", "completed"}
CREDIT = {"haben", "credit"}
DEBIT = {"soll", "debit"}
# Einbehalte und Reserven: Geld bleibt auf dem Konto, nur nicht verfügbar
HOLD = re.compile(r"zurückbehalt|einbehalt|reserve|\bhold\b", re.IGNORECASE)
# Geld zwischen PayPal und dem eigenen Bankkonto (Abbuchung, Aufladung, Finanzierung per
# Lastschrift)
BANK = re.compile(r"bank", re.IGNORECASE)


class PaypalError(ValueError):
    """Datei ist keine lesbare PayPal-CSV; Text auf Deutsch."""


@dataclass(frozen=True)
class Row:
    """Eine Buchung aus der CSV: Entry wie bei CAMT plus Kennungen für Prüfsumme und Gegenseite."""

    entry: Entry
    ref: str  # Transaktionscode, bei Gebühren mit „:fee“
    counterparty_email: str
    fee: bool = False


@dataclass(frozen=True)
class Report:
    rows: list[Row] = field(default_factory=list)
    # Guthaben nach der letzten Buchung: (Betrag, Datum)
    closing_balance: tuple[Decimal, date] | None = None
    pending: int = 0  # nicht abgeschlossen
    other: int = 0  # andere Währung, Einbehalt, Hinweiszeile, ohne Betrag


def looks_like(data: bytes) -> bool:
    """CSV statt XML: beginnt (nach BOM und Leerraum) nicht mit „<“."""
    return not data.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<")


def recognized(data: bytes) -> bool:
    """CSV mit den Spalten des PayPal-Berichts (seit 0.99, sonst Umsatzliste einer Bank)."""
    try:
        text = _text(data)
        sample = text[:4096]
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
        _columns(next(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)))
    except (PaypalError, StopIteration, csv.Error):
        return False
    return True


def _amount(value: str) -> Decimal | None:
    """„1.234,56“, „-1,234.56“, „12,5“ oder „12.50“ → Decimal; leer → None."""
    value = value.strip().replace(" ", "").replace(" ", "")
    if not value:
        return None
    comma, dot = value.rfind(","), value.rfind(".")
    if comma > dot:
        value = value.replace(".", "").replace(",", ".")
    else:
        value = value.replace(",", "")
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", value):
        return None
    try:
        return Decimal(value).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _date(value: str) -> date | None:
    """TT.MM.JJJJ, TT/MM/JJJJ oder JJJJ-MM-TT."""
    value = value.strip()
    try:
        if m := re.fullmatch(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", value):
            return date(int(m[3]), int(m[2]), int(m[1]))
        if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value):
            return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None
    return None


def _text(data: bytes) -> str:
    if not data or len(data) > MAX_BYTES:
        raise PaypalError("Datei ist leer oder größer als 10 MB")
    if b"\x00" in data[:4096]:
        raise PaypalError(NOT_PAYPAL)
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _columns(header: list[str]) -> dict[str, int]:
    names = [h.strip().strip("﻿") for h in header]
    found = {}
    for key, options in COLUMNS.items():
        for option in options:
            if option in names:
                found[key] = names.index(option)
                break
    if any(key not in found for key in REQUIRED):
        raise PaypalError(NOT_PAYPAL)
    return found


def parse(data: bytes, own_email: str = "") -> Report:
    """PayPal-CSV lesen. `own_email` ist die E-Mail des eigenen PayPal-Kontos: Die Gegenseite
    ist die andere der beiden Adressen. PaypalError mit deutschem Text, wenn das nicht geht."""
    text = _text(data)
    sample = text[:4096]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        header = next(reader)
    except (StopIteration, csv.Error) as exc:
        raise PaypalError(NOT_PAYPAL) from exc
    col = _columns(header)
    own = own_email.strip().lower()

    rows: list[Row] = []
    pending = other = 0
    last: tuple[date, str, int, Decimal] | None = None
    try:
        records = list(reader)
    except csv.Error as exc:
        raise PaypalError(NOT_PAYPAL) from exc
    for index, record in enumerate(records):
        if not any(cell.strip() for cell in record):
            continue

        def get(key: str, record=record) -> str:
            i = col.get(key)
            return record[i].strip() if i is not None and i < len(record) else ""

        if get("status").lower() not in COMPLETED:
            pending += 1
            continue
        kind = get("type")
        impact = get("impact").lower()
        gross = _amount(get("gross"))
        on = _date(get("date"))
        currency = get("currency").upper() or "EUR"
        if (
            impact not in CREDIT | DEBIT
            and impact
            or HOLD.search(kind)
            or gross is None
            or on is None
            or currency != "EUR"
        ):
            other += 1
            continue
        if impact in DEBIT and gross > 0 or impact in CREDIT and gross < 0:
            gross = -gross
        fee = _amount(get("fee")) or Decimal("0.00")
        balance = _amount(get("balance"))
        if balance is not None:
            key = (on, get("time"), index, balance)
            if last is None or key[:3] >= last[:3]:
                last = key

        code = get("code")
        if not code:
            other += 1
            continue
        sender, recipient = get("from").lower(), get("to").lower()
        email = sender if gross > 0 else recipient
        if own and email == own:
            email = recipient if email == sender else sender
        if email == own:
            email = ""
        name = get("name")
        if not name and not email and BANK.search(kind):
            name = "PayPal (eigenes Bankkonto)"
        parts = [get("subject"), get("note"), get("item")]
        if invoice := get("invoice"):
            parts.append(f"Rechnungsnummer {invoice}")
        remittance = " ".join(dict.fromkeys(p for p in parts if p))

        if gross != 0:
            rows.append(
                Row(
                    entry=Entry(
                        booking_date=on,
                        value_date=on,
                        amount=gross,
                        currency="EUR",
                        status="BOOK",
                        end_to_end=code,
                        mandate_id="",
                        counterparty_name=name,
                        counterparty_iban="",
                        remittance=remittance,
                        info=kind,
                    ),
                    ref=code,
                    counterparty_email=email,
                )
            )
        if fee != 0:
            rows.append(
                Row(
                    entry=Entry(
                        booking_date=on,
                        value_date=on,
                        amount=fee,
                        currency="EUR",
                        status="BOOK",
                        end_to_end=code,
                        mandate_id="",
                        counterparty_name="PayPal",
                        counterparty_iban="",
                        remittance=f"Gebühr zu {code}" + (f" ({name})" if name else ""),
                        info="PayPal-Gebühr",
                    ),
                    ref=f"{code}:fee",
                    counterparty_email="",
                    fee=True,
                )
            )
        elif gross == 0:
            other += 1
    closing = (last[3], last[0]) if last is not None else None
    return Report(rows=rows, closing_balance=closing, pending=pending, other=other)


def row_hash(salt: str, ref: str) -> str:
    """Prüfsumme einer PayPal-Buchung aus dem Transaktionscode (mit dem Zufallswert des
    Kontos, wie bei CAMT)."""
    return hashlib.sha256(f"{salt}|paypal|{ref}".encode()).hexdigest()
