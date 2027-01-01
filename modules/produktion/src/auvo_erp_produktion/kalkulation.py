"""Preiskalkulation (reine Rechnung, ohne Datenbank).

Bewusst als eigene Funktion gehalten: Eingabe sind Zeilen mit Mengen und Preisen, Ausgabe ist
die Kostenaufstellung. So lässt sich dieselbe Rechnung später für normale Artikel (Einkaufspreis
plus Gemeinkosten) und mehrstufig für produzierbare Artikel wiederverwenden.
"""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class CostLine:
    kind: str  # material | labor
    quantity: Decimal
    unit_price: Decimal  # Material: EK netto je Einheit; Arbeit: Stundensatz


@dataclass(frozen=True)
class Costing:
    material_cost: Decimal
    labor_cost: Decimal
    overhead_cost: Decimal
    total_cost: Decimal
    cost_per_unit: Decimal | None
    sell_price_net: Decimal | None
    margin_per_unit: Decimal | None


def sell_net_from_gross(gross: Decimal, tax_rate_percent: Decimal, small_business: bool) -> Decimal:
    """Netto-Verkaufspreis aus dem Bruttopreis (Kleinunternehmer: brutto = netto)."""
    if small_business or tax_rate_percent == 0:
        return gross
    return gross / (Decimal(1) + tax_rate_percent / Decimal(100))


def calculate(
    lines: list[CostLine],
    *,
    finished_quantity: Decimal,
    overhead_percent: Decimal,
    sell_price_gross: Decimal | None,
    tax_rate_percent: Decimal = Decimal(0),
    small_business: bool = False,
) -> Costing:
    """Kostenaufstellung: Material + Arbeit + Gemeinkosten, je Stück und Deckung."""
    material = sum(
        (line.quantity * line.unit_price for line in lines if line.kind == "material"), Decimal(0)
    )
    labor = sum(
        (line.quantity * line.unit_price for line in lines if line.kind == "labor"), Decimal(0)
    )
    overhead = (material + labor) * overhead_percent / Decimal(100)
    total = material + labor + overhead
    per_unit = total / finished_quantity if finished_quantity > 0 else None
    sell_net = (
        sell_net_from_gross(sell_price_gross, tax_rate_percent, small_business)
        if sell_price_gross is not None
        else None
    )
    margin = (sell_net - per_unit) if (sell_net is not None and per_unit is not None) else None
    return Costing(material, labor, overhead, total, per_unit, sell_net, margin)
