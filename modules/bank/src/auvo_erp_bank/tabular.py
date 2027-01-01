"""Umsatzlisten beliebiger Banken aus CSV oder Excel lesen (seit 0.99). Ohne Datenbank, damit es
sich ohne App testen lässt.

Jede Bank nennt und ordnet ihre Spalten anders. Der Benutzer bestätigt einmal je Konto, welche
Spalte was bedeutet; Vorschläge kommen aus üblichen Überschriften (`ALIASES`). Feste Vorlagen je
Bank gibt es mit Absicht nicht, weil die Banken ihre Listen ohne Ankündigung ändern.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api

from .camt import Entry
from .matching import iban_valid, normalize_iban

SCAN = 30  # so weit oben müssen die Überschriften stehen

# Bedeutung → (Bezeichnung, übliche Überschriften)
TARGETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "date": (
        "Buchungstag",
        ("Buchungstag", "Buchungsdatum", "Buchung", "Datum", "Belegdatum", "Transaktionsdatum",
         "Umsatzdatum", "Booking Date", "Date", "Completed Date", "Settlement Date"),
    ),
    "value_date": (
        "Wertstellung",
        ("Wertstellung", "Wertstellungsdatum", "Wertstellungstag", "Valuta", "Valutadatum",
         "Value Date"),
    ),
    "amount": (
        "Betrag (mit Vorzeichen)",
        ("Betrag", "Betrag EUR", "Betrag in EUR", "Umsatz", "Umsatz in EUR", "Umsatz EUR",
         "Buchungsbetrag", "Amount", "Amount EUR", "Total Amount"),
    ),
    "debit": (
        "Betrag Ausgang (Soll)",
        ("Soll", "Soll EUR", "Ausgang", "Ausgaben", "Belastung", "Lastschrift", "Debit"),
    ),
    "credit": (
        "Betrag Eingang (Haben)",
        ("Haben", "Haben EUR", "Eingang", "Einnahmen", "Gutschrift", "Credit"),
    ),
    "sign": (
        "Kennzeichen Soll/Haben",
        ("Soll/Haben", "S/H", "Soll/Haben-Kennzeichen", "Vorzeichen", "Debit/Credit"),
    ),
    "name": (
        "Gegenseite",
        ("Beguenstigter/Zahlungspflichtiger", "Name Zahlungsbeteiligter", "Zahlungsbeteiligter",
         "Auftraggeber/Empfänger", "Empfänger/Auftraggeber", "Auftraggeber/Begünstigter",
         "Empfänger/Zahlungspflichtiger", "Empfänger/Zahlungspflichtiger/Auftraggeber",
         "Name", "Partner Name", "Gegenpartei", "Counterparty", "Händler", "Payee",
         "Counterparty Name"),
    ),
    "payee": ("Empfänger", ("Zahlungsempfänger", "Zahlungsempfänger*in", "Empfänger",
                            "Begünstigter")),
    "payer": ("Zahler", ("Zahlungspflichtiger", "Zahlungspflichtige*r", "Auftraggeber", "Zahler")),
    "iban": (
        "IBAN der Gegenseite",
        ("IBAN", "Kontonummer/IBAN", "IBAN Zahlungsbeteiligter", "Partner IBAN", "Gegenkonto",
         "IBAN der Gegenseite", "Account Number", "Counterparty IBAN", "IBAN Gegenkonto"),
    ),
    "purpose": (
        "Verwendungszweck",
        ("Verwendungszweck", "Zweck", "Beschreibung", "Payment Reference", "Reference",
         "Description", "Referenz", "Notiz", "Mitteilung"),
    ),
    "info": (
        "Buchungstext / Art",
        ("Buchungstext", "Umsatzart", "Umsatztyp", "Transaktionstyp", "Art", "Typ", "Type",
         "Vorgang", "Payment Method"),
    ),
    "end_to_end": (
        "Ende-zu-Ende-Referenz",
        ("Kundenreferenz (End-to-End)", "Kundenreferenz", "Ende-zu-Ende-Referenz",
         "End-to-End-Referenz", "End to End Id"),
    ),
    "mandate_id": ("Mandatsreferenz", ("Mandatsreferenz", "Mandat")),
    "currency": ("Währung", ("Währung", "Waehrung", "Currency")),
    "status": ("Status (gebucht, vorgemerkt)", ("Status", "Umsatzstatus", "Info", "State")),
    "balance": (
        "Kontostand nach Buchung",
        ("Saldo", "Saldo nach Buchung", "Kontostand", "Kontostand nach Buchung", "Balance",
         "Saldo EUR", "Saldo in EUR"),
    ),
    "own_iban": (
        "Eigenes Konto",
        ("Auftragskonto", "IBAN Auftragskonto", "Eigene IBAN", "Eigenes Konto"),
    ),
}  # fmt: skip
REPEAT = ("purpose",)  # darf mehrfach vorkommen
_ALIASES = {
    core_api.normalize_heading(name): key for key, (_, names) in TARGETS.items() for name in names
}
_PENDING = re.compile(r"vorgemerkt|vormerk|pending|ausstehend|offen|reserviert|nicht gebucht", re.I)
_FAILED = re.compile(r"abgelehnt|storniert|fehlgeschlagen|declined|failed|rejected|cancel", re.I)
_DEBIT = {"s", "soll", "d", "debit", "dbit", "-"}
_CREDIT = {"h", "haben", "c", "credit", "crdt", "+"}
_CENT = Decimal("0.01")
_IBAN = re.compile(r"[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){10,30}")


class TabularError(ValueError):
    """Zuordnung oder Datei passt nicht; Text auf Deutsch."""


@dataclass(frozen=True)
class Layout:
    """Lage der Überschriften und Bedeutung der Spalten (Nummer → Schlüssel aus TARGETS)."""

    header: int  # Stelle in `RawTable.rows`
    mapping: dict[int, str]
    flip: bool = False  # Vorzeichen umkehren (Kreditkarten zeigen Ausgaben oft positiv)


@dataclass(frozen=True)
class Report:
    rows: list[tuple[Entry, str]] = field(default_factory=list)  # Buchung, Kennung
    pending: int = 0  # vorgemerkt oder ohne Buchungstag
    failed: int = 0  # abgelehnt oder storniert
    ignored: int = 0  # weder Datum noch Betrag, z. B. Summenzeilen
    problems: list[str] = field(default_factory=list)
    # Beträge gegen die Saldospalte: ok, flipped (Vorzeichen verdreht), mismatch oder None
    balance_check: str | None = None
    closing: tuple[Decimal, date] | None = None


def headers(table: core_api.RawTable, at: int) -> list[str]:
    width = max(len(cells) for _, cells in table.rows[at:])
    cells = [" ".join(c.split())[:200] for c in table.rows[at][1]]
    return [(cells[i] if i < len(cells) else "") or f"Spalte {i + 1}" for i in range(width)]


def suggest(names: list[str]) -> dict[int, str]:
    """Vorschlag aus den Überschriften; jede Bedeutung nur einmal, außer REPEAT."""
    out: dict[int, str] = {}
    for i, name in enumerate(names):
        key = _ALIASES.get(core_api.normalize_heading(name))
        if key and (key in REPEAT or key not in out.values()):
            out[i] = key
    # „Betrag“ und dazu Soll/Haben getrennt: es zählt nur der Betrag
    if "amount" in out.values():
        out = {i: k for i, k in out.items() if k not in ("debit", "credit")}
    return out


def find(table: core_api.RawTable, stored: dict | None) -> tuple[Layout, bool]:
    """Überschriften finden: erst die gemerkten des Kontos, sonst die Zeile mit den meisten
    bekannten Spalten. Der zweite Wert sagt, ob die gemerkte Zuordnung passt."""
    top = range(min(SCAN, len(table.rows)))
    if stored:
        for i in top:
            if headers(table, i) == stored["headers"]:
                mapping = {int(k): v for k, v in stored["mapping"].items()}
                return Layout(i, mapping, stored["flip"]), True

    def score(i: int) -> tuple[int, int]:
        return len(set(suggest(headers(table, i)).values())), -i

    best = max(top, key=score)
    if not score(best)[0]:
        best = max(top, key=lambda i: (len(table.rows[i][1]), -i))
    return Layout(best, suggest(headers(table, best))), False


def check_layout(table: core_api.RawTable, layout: Layout) -> str | None:
    """Was an der Zuordnung fehlt, None wenn sie reicht."""
    if not 0 <= layout.header < min(SCAN, len(table.rows)):
        return "Die Zeile mit den Überschriften gibt es nicht"
    width = len(headers(table, layout.header))
    keys = list(layout.mapping.values())
    if any(not 0 <= i < width for i in layout.mapping) or any(k not in TARGETS for k in keys):
        return "Die Zuordnung passt nicht zur Datei"
    double = next((k for k in keys if k not in REPEAT and keys.count(k) > 1), None)
    if double:
        return f"„{TARGETS[double][0]}“ ist mehrfach zugeordnet"
    if "date" not in keys:
        return "Es fehlt die Spalte mit dem Buchungstag"
    if "amount" in keys and {"debit", "credit"} & set(keys):
        return "Entweder ein Betrag mit Vorzeichen oder Soll und Haben getrennt zuordnen"
    if "amount" not in keys and not {"debit", "credit"} <= set(keys):
        return "Es fehlt die Spalte mit dem Betrag (oder Soll und Haben)"
    return None


def own_ibans(table: core_api.RawTable, layout: Layout) -> set[str]:
    """IBANs des eigenen Kontos laut Datei: über der Tabelle und in der Spalte „Eigenes Konto“."""
    texts = [c for _, cells in table.rows[: layout.header] for c in cells]
    column = next((i for i, k in layout.mapping.items() if k == "own_iban"), None)
    if column is not None:
        texts += {c[column] for _, c in table.rows[layout.header + 1 :] if column < len(c)}
    found = {normalize_iban(m) for t in texts for m in _IBAN.findall(t.upper())}
    return {i for i in found if iban_valid(i)}


def _day(text: str) -> date:
    head = re.split(r"[ T]", text.strip())[0]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            value = datetime.strptime(head, fmt).date()
        except ValueError:
            continue
        if value.year >= 1990:
            return value
    raise ValueError(f"„{text}“ ist kein Datum")


def _money(text: str, point: bool | None) -> Decimal:
    """Betrag auch mit Vorzeichen hinten („12,50-“) oder Kennzeichen („12,50 S“)."""
    raw = text.strip()
    if m := re.fullmatch(r"(.*\d)\s*([-−+SH])", raw):
        raw = ("-" if m[2] in "-−S" else "") + m[1]
    return core_api.parse_decimal(raw, point).quantize(_CENT, ROUND_HALF_UP)


def _balance_check(rows: list[tuple[Decimal, Decimal | None]]) -> tuple[str | None, bool]:
    """Beträge gegen die Salden aufeinanderfolgender Zeilen prüfen; Banken listen auf- oder
    absteigend. Rückgabe: (Ergebnis, neueste zuerst)."""
    if len(rows) < 2 or any(b is None for _, b in rows):
        return None, False
    pairs = list(zip(rows, rows[1:], strict=False))
    for sign, result in ((1, "ok"), (-1, "flipped")):
        if all(b[1] == a[1] + sign * b[0] for a, b in pairs):
            return result, False
        if all(a[1] == b[1] + sign * a[0] for a, b in pairs):
            return result, True
    return "mismatch", False


def parse(table: core_api.RawTable, layout: Layout) -> Report:
    """Buchungen lesen. Nicht lesbare Zeilen stehen in `problems`, nichts fällt still weg."""
    if problem := check_layout(table, layout):
        raise TabularError(problem)
    body = table.rows[layout.header + 1 :]
    columns: dict[str, list[int]] = {}
    for i, key in sorted(layout.mapping.items()):
        columns.setdefault(key, []).append(i)

    def get(cells: list[str], key: str) -> str:
        found = [" ".join(cells[i].split()) for i in columns.get(key, ()) if i < len(cells)]
        return " ".join(t for t in found if t)

    points = {
        key: core_api.point_is_decimal(t for _, c in body if (t := get(c, key)))
        for key in ("amount", "debit", "credit", "balance")
    }

    def amount(cells: list[str]) -> Decimal | None:
        if text := get(cells, "amount"):
            value = _money(text, points["amount"])
            mark = get(cells, "sign").lower()
            if mark in _DEBIT:
                value = -abs(value)
            elif mark in _CREDIT:
                value = abs(value)
            elif mark:
                raise ValueError(f"Kennzeichen „{mark}“ ist unbekannt")
            elif "sign" in columns:
                raise ValueError("Kennzeichen Soll/Haben fehlt")
        else:
            parts = [
                sign * abs(value)
                for key, sign in (("credit", 1), ("debit", -1))
                if (text := get(cells, key)) and (value := _money(text, points[key]))
            ]
            if len(parts) > 1:
                raise ValueError("Soll und Haben sind beide gefüllt")
            if not parts:
                return None
            value = parts[0]
        return -value if layout.flip else value

    rows: list[tuple[Entry, str]] = []
    money: list[tuple[Decimal, Decimal | None]] = []
    problems: list[str] = []
    seen: dict[str, int] = {}
    pending = failed = ignored = 0
    for number, cells in body:
        when, state = get(cells, "date"), get(cells, "status")
        try:
            value = amount(cells)
            trouble = None
        except ValueError as exc:
            value, trouble = None, str(exc)
        try:
            on = _day(when) if when else None
        except ValueError as exc:
            if value is None:
                ignored += 1  # Zwischenüberschrift oder Fußzeile
            else:
                problems.append(f"Zeile {number}: {exc}")
            continue
        if trouble:
            problems.append(f"Zeile {number}: {trouble}")
            continue
        if value is None:
            if on is None:
                ignored += 1
            else:
                problems.append(f"Zeile {number}: Betrag fehlt")
            continue
        if _FAILED.search(state):
            failed += 1
            continue
        if on is None or _PENDING.search(state):
            pending += 1
            continue
        try:
            valued = _day(get(cells, "value_date")) if get(cells, "value_date") else None
        except ValueError:
            valued = None
        name = get(cells, "name")
        if not name:
            sides = ("payee", "payer") if value < 0 else ("payer", "payee")
            name = get(cells, sides[0]) or get(cells, sides[1])
        entry = Entry(
            booking_date=on,
            value_date=valued,
            amount=value,
            currency=(get(cells, "currency") or "EUR").upper().replace("€", "EUR"),
            status="BOOK",
            end_to_end=get(cells, "end_to_end"),
            mandate_id=get(cells, "mandate_id"),
            counterparty_name=name,
            counterparty_iban=normalize_iban(get(cells, "iban"))[:34],
            remittance=get(cells, "purpose"),
            info=get(cells, "info"),
        )
        key = "|".join(
            (on.isoformat(), str(value), entry.currency, name, entry.counterparty_iban,
             entry.remittance, entry.info, entry.end_to_end)
        )  # fmt: skip
        seen[key] = seen.get(key, 0) + 1
        rows.append((entry, f"{key}|{seen[key]}"))
        try:
            text = get(cells, "balance")
            money.append((value, _money(text, points["balance"]) if text else None))
        except ValueError:
            money.append((value, None))
    check, newest_first = _balance_check(money)
    closing = None
    if check == "ok":
        last = 0 if newest_first else -1
        closing = (money[last][1], rows[last][0].booking_date)
    return Report(rows, pending, failed, ignored, problems, check, closing)


def row_hash(salt: str, ref: str) -> str:
    """Prüfsumme einer Zeile (mit dem Zufallswert des Kontos, wie bei CAMT)."""
    return hashlib.sha256(f"{salt}|table|{ref}".encode()).hexdigest()


def remembered(table: core_api.RawTable, layout: Layout) -> dict:
    """Was am Konto gespeichert wird: Überschriften und Zuordnung, keine Umsätze."""
    return {
        "headers": headers(table, layout.header),
        "mapping": {str(i): k for i, k in sorted(layout.mapping.items())},
        "flip": layout.flip,
    }
