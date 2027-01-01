"""Belegpositionen: gemeinsame Rechenregeln und Zeilen für Vorlagen (Angebote, Aufträge,
Rechnungen). Ohne Datenbank, für Module über `core_api` (`compute_totals`, `line_values`).

Alles wird brutto gerechnet:
- Position: Menge × Einzelpreis brutto, abzüglich Positionsrabatt in %, auf Cent gerundet
  (kaufmännisch).
- Gesamtrabatt in % gilt für jede Steuersatz-Gruppe (Summe der Positionen je Satz), danach
  wieder auf Cent gerundet. Rabattbetrag = Summe vorher − Summe nachher.
- Umsatzsteuer je Gruppe aus dem Bruttobetrag herausgerechnet: brutto × Satz / (100 + Satz),
  auf Cent gerundet; netto = brutto − Steuer. Kleinunternehmer: keine Steuer, netto = brutto.
- Beleg ohne Umsatzsteuer (`tax_case`): Der Satz der Position wird aus
  dem Einzelpreis herausgerechnet (auf Cent bzw. so viele Nachkommastellen, wie der Bruttopreis
  hat), weiter wie oben mit 0 %. Bei EU und Drittland bilden Waren und Leistungen je eine Gruppe.
- Überschriften und Texte zählen nicht; eine Zwischensumme zeigt die Summe der Positionen seit
  der letzten Zwischensumme (bzw. seit Beginn).

Negative Mengen oder Preise (Storno, Gutschrift) folgen denselben Regeln; gerundet wird
symmetrisch (−0,125 → −0,13).

Das Frontend rechnet für die Vorschau gleich (`previewTotals` in `@auvo/core`); beide
gemeinsam ändern.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol

from .service import format_money, format_number
from .tax_case import BY_SUPPLY

CENT = Decimal("0.01")
LINE_KINDS = ("item", "free", "text", "heading", "subtotal")
PRICED = ("item", "free")  # Positionsarten mit Preis

# Einheiten nach UN/ECE Recommendation 20 (Codes wie in der E-Rechnung)
UNITS = {
    "C62": "Stück",
    "SET": "Set",
    "PR": "Paar",
    "HUR": "Stunde",
    "DAY": "Tag",
    "MTR": "Meter",
    "MTK": "Quadratmeter",
    "KGM": "Kilogramm",
    "LTR": "Liter",
    "LS": "Pauschale",
}


def cents(value: Decimal) -> Decimal:
    """Kaufmännisch auf Cent, auch negativ symmetrisch (−0,125 → −0,13)."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def signed_money(value: Decimal) -> str:
    """Betrag mit Vorzeichen (typografisches Minus): −15,00 bzw. +15,00 (Rabatt im Storno)."""
    if value < 0:
        return f"−{format_money(-value)}"
    return f"+{format_money(value)}" if value > 0 else format_money(value)


@dataclass(frozen=True)
class LineInput:
    kind: str  # item | free | text | heading | subtotal
    quantity: Decimal = Decimal(0)
    unit_price_gross: Decimal = Decimal(0)
    discount_percent: Decimal = Decimal(0)
    tax_rate: Decimal = Decimal(0)
    is_service: bool = False


@dataclass(frozen=True)
class VatGroup:
    rate: Decimal
    gross: Decimal
    net: Decimal
    vat: Decimal
    is_service: bool = False  # nur bei Belegen ohne Umsatzsteuer unterschieden


@dataclass(frozen=True)
class Totals:
    # je Position: Summe (Positionen mit Preis, Zwischensummen) oder None
    line_totals: list[Decimal | None]
    lines_gross: Decimal  # Summe der Positionen vor dem Gesamtrabatt
    discount_amount: Decimal
    total_gross: Decimal
    total_net: Decimal
    total_vat: Decimal
    vat_groups: list[VatGroup] = field(default_factory=list)


class DocumentLine(Protocol):
    """Was eine gespeicherte Position (Modell eines Moduls) mitbringen muss."""

    kind: str
    item_number: str | None
    name: str | None
    description: str | None
    quantity: Decimal
    unit: str | None
    unit_price_gross: Decimal
    discount_percent: Decimal
    tax_rate: Decimal


def net_price(price: Decimal, rate: Decimal) -> Decimal:
    """Einzelpreis ohne Umsatzsteuer: auf Cent, bei feineren Bruttopreisen auf vier Stellen."""
    price = Decimal(price)
    if not rate:
        return price
    step = CENT if price == price.quantize(CENT) else Decimal("0.0001")
    return (price * 100 / (100 + Decimal(rate))).quantize(step, rounding=ROUND_HALF_UP)


def line_total(line: LineInput) -> Decimal:
    gross = line.quantity * line.unit_price_gross
    return cents(gross * (100 - line.discount_percent) / 100)


def compute_totals(
    lines: Sequence[LineInput | DocumentLine],
    discount_percent: Decimal = Decimal(0),
    *,
    small_business: bool,
    tax_case: str | None = None,
) -> Totals:
    """Summen eines Belegs. Nimmt `LineInput` oder gespeicherte Positionen (gleiche Felder).
    `tax_case`: Beleg ohne Umsatzsteuer, alle Preise netto (seit 0.96)."""
    untaxed = bool(tax_case) and not small_business
    by_supply = untaxed and tax_case in BY_SUPPLY
    totals: list[Decimal | None] = []
    groups: dict[tuple[Decimal, bool], Decimal] = {}
    running = Decimal(0)
    for line in lines:
        if line.kind in PRICED:
            price = Decimal(line.unit_price_gross)
            total = line_total(
                LineInput(
                    line.kind,
                    Decimal(line.quantity),
                    net_price(price, line.tax_rate) if untaxed else price,
                    Decimal(line.discount_percent),
                    Decimal(line.tax_rate),
                )
            )
            totals.append(total)
            running += total
            rate = Decimal(0) if small_business or untaxed else Decimal(line.tax_rate)
            key = (rate, by_supply and bool(getattr(line, "is_service", False)))
            groups[key] = groups.get(key, Decimal(0)) + total
        elif line.kind == "subtotal":
            totals.append(running)
            running = Decimal(0)
        else:
            totals.append(None)

    lines_gross = sum(groups.values(), Decimal(0))
    vat_groups = []
    for rate, service in sorted(groups, key=lambda k: (-k[0], k[1])):
        gross = cents(groups[rate, service] * (100 - discount_percent) / 100)
        vat = cents(gross * rate / (100 + rate)) if rate else Decimal("0.00")
        vat_groups.append(VatGroup(rate, gross, gross - vat, vat, service))
    total_gross = sum((g.gross for g in vat_groups), Decimal("0.00"))
    total_vat = sum((g.vat for g in vat_groups), Decimal("0.00"))
    return Totals(
        line_totals=totals,
        lines_gross=cents(lines_gross),
        discount_amount=cents(lines_gross) - total_gross,
        total_gross=total_gross,
        total_net=total_gross - total_vat,
        total_vat=total_vat,
        vat_groups=vat_groups if not small_business else [],
    )


def line_values(
    lines: Sequence[DocumentLine],
    discount_percent: Decimal,
    *,
    small_business: bool,
    tax_case: str | None = None,
) -> tuple[dict, dict]:
    """Platzhalter (Summen) und Zeilenschleifen `lines`, `summary`, `vats` für die Vorlage,
    Namen wie in Dolibarr (siehe LINE_VARIABLES, LINE_ROWS)."""
    totals = compute_totals(
        lines, discount_percent, small_business=small_business, tax_case=tax_case
    )
    untaxed = bool(tax_case) and not small_business
    rows = []
    pos = 0
    for line, total in zip(lines, totals.line_totals, strict=True):
        name = "Zwischensumme" if line.kind == "subtotal" else (line.name or "")
        row = {
            "line_pos": "",
            "line_ref": line.item_number or "",
            "line_product_label": name,
            "line_desc": line.description or "",
            "line_fulldesc": "\n".join(x for x in (name, line.description or "") if x),
            "line_qty": "",
            "line_unit": "",
            "line_vatrate": "",
            "line_up_locale": "",
            "line_up_ttc_locale": "",
            "line_discount_percent": "",
            "line_price_ht_locale": "",
            "line_price_ttc_locale": format_money(total) if total is not None else "",
        }
        if line.kind in PRICED:
            pos += 1
            rate = Decimal(0) if small_business or untaxed else Decimal(line.tax_rate)
            price = line.unit_price_gross
            if untaxed:
                price = net_price(price, line.tax_rate)
            factor = 100 / (100 + rate)
            row |= {
                "line_pos": str(pos),
                "line_qty": format_number(line.quantity),
                "line_unit": UNITS.get(line.unit or "", line.unit or ""),
                "line_vatrate": format_number(rate if untaxed else line.tax_rate),
                "line_up_locale": format_money(price * factor),
                "line_up_ttc_locale": format_money(price),
                "line_discount_percent": (
                    f"{format_number(line.discount_percent)} %" if line.discount_percent else ""
                ),
                "line_price_ht_locale": format_money((total or 0) * factor),
            }
        rows.append(row)

    summary = []
    if discount_percent:
        summary = [
            {"sum_label": "Summe Positionen", "sum_value": f"{format_money(totals.lines_gross)} €"},
            {
                "sum_label": f"Rabatt {format_number(discount_percent)} %",
                "sum_value": f"{signed_money(-totals.discount_amount)} €",
            },
        ]
    vats = [
        {
            "vat_rate": format_number(g.rate),
            "vat_net_locale": format_money(g.net),
            "vat_amount_locale": format_money(g.vat),
        }
        for g in totals.vat_groups
        if g.rate
    ]
    values = {
        "object_lines_total_locale": format_money(totals.lines_gross),
        "object_discount_percent": format_number(discount_percent),
        "object_discount_locale": format_money(totals.discount_amount),
        "object_total_ht_locale": format_money(totals.total_net),
        "object_total_vat_locale": format_money(totals.total_vat),
        "object_total_ttc_locale": format_money(totals.total_gross),
    }
    return values, {"lines": rows, "summary": summary, "vats": vats}


# Beschreibung für System → Dokumentvorlagen (Belegarten mit Positionen)
LINE_VARIABLES = {
    "object_lines_total_locale": "Summe der Positionen brutto (vor Gesamtrabatt)",
    "object_discount_percent": "Gesamtrabatt in %",
    "object_discount_locale": "Gesamtrabatt in €",
    "object_total_ht_locale": "Gesamtbetrag netto",
    "object_total_vat_locale": "Umsatzsteuer gesamt",
    "object_total_ttc_locale": "Gesamtbetrag brutto",
}
LINE_ROWS = {
    "lines": {
        "line_pos": "Positionsnummer (leer bei Text und Überschrift)",
        "line_ref": "Artikelnummer",
        "line_product_label": "Bezeichnung",
        "line_desc": "Beschreibung",
        "line_fulldesc": "Bezeichnung und Beschreibung",
        "line_qty": "Menge",
        "line_unit": "Einheit",
        "line_vatrate": "Steuersatz in %",
        "line_up_locale": "Einzelpreis netto",
        "line_up_ttc_locale": "Einzelpreis brutto",
        "line_discount_percent": "Rabatt in % (leer ohne Rabatt)",
        "line_price_ht_locale": "Gesamt netto",
        "line_price_ttc_locale": "Gesamt brutto (bei Zwischensummen die Zwischensumme)",
    },
    "summary": {"sum_label": "Zwischensumme bzw. Rabatt", "sum_value": "Betrag"},
    "vats": {
        "vat_rate": "Steuersatz",
        "vat_net_locale": "Nettobetrag zum Satz",
        "vat_amount_locale": "Steuer zum Satz",
    },
}
