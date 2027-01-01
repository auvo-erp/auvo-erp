"""Preisregeln für Artikel, Varianten und Staffeln (ohne Datenbank, gut testbar).

- Alle Preise sind brutto mit vier Nachkommastellen (kaufmännisch gerundet).
- Variante: Grundpreis plus Aufpreise ihrer Ausprägungen; Prozent-Aufpreise beziehen sich
  auf den Grundpreis und werden addiert, nicht verkettet.
- Staffel: Am Grundartikel gilt ab `min_qty` ein anderer Grundpreis. Die Menge zählt über
  alle Varianten desselben Grundartikels (das summiert der Aufrufer, z. B. ein Angebot).
  Varianten rechnen ihre Aufpreise dann auf den Staffelpreis. Ein von Hand gesetzter
  Variantenpreis sinkt um denselben Betrag wie der Grundpreis.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

FOUR = Decimal("0.0001")


def q4(value: Decimal) -> Decimal:
    return value.quantize(FOUR, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Surcharge:
    kind: str  # amount | percent
    value: Decimal


def with_surcharges(base: Decimal, surcharges: Iterable[Surcharge]) -> Decimal:
    total = base
    for s in surcharges:
        total += s.value if s.kind == "amount" else base * s.value / 100
    return q4(max(total, Decimal(0)))


def tier_price(base: Decimal, tiers: Iterable[tuple[Decimal, Decimal]], qty: Decimal) -> Decimal:
    """Grundpreis für die Menge: Staffel mit der größten erreichten Mindestmenge."""
    price, reached = base, Decimal(0)
    for min_qty, tier in tiers:
        if min_qty <= qty and min_qty > reached:
            price, reached = tier, min_qty
    return price


def unit_price(
    *,
    base_price: Decimal,
    tiers: Iterable[tuple[Decimal, Decimal]],
    qty: Decimal,
    surcharges: Iterable[Surcharge] = (),
    manual_price: Decimal | None = None,
) -> Decimal:
    """Einzelpreis brutto. Für einen Grundartikel ohne Aufpreise, für eine Variante mit ihren
    Aufpreisen bzw. ihrem Preis von Hand (`manual_price`)."""
    base_at_qty = tier_price(base_price, tiers, qty)
    if manual_price is not None:
        return q4(max(manual_price - (base_price - base_at_qty), Decimal(0)))
    return with_surcharges(base_at_qty, surcharges)
