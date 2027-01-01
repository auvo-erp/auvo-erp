"""Material eines Kundenauftrags: was es gekostet hat und was übrig bleibt.

1. Für den Auftrag bestellte Ware (Position merkt sich den Auftrag): laut gebuchter Rechnung mit
   anteiligen Nebenkosten; was noch nicht berechnet ist, laut Bestellung.
2. Material aus dem Lager: Artikel im Auftrag und Verbrauch der Produktionsaufträge, soweit nicht
   schon unter 1 bestellt, zum letzten Einkaufspreis. Selbst gefertigte Artikel zählen über ihr
   Material, nicht noch einmal selbst.

Kleinunternehmer bekommen die Vorsteuer nicht zurück: dann zählt alles brutto, sonst netto.
Arbeitszeit und Skonto sind nicht enthalten.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import invoices, service
from .matching import ZERO, extras_share
from .models import PurchaseOrder, PurchaseOrderLine

try:
    from auvo_erp_produktion import public as _production
except ImportError:  # Modul Produktion nicht installiert
    _production = None

CENT = Decimal("0.01")
DEFAULT_TAX = Decimal(19)  # freie Positionen ohne Artikel


@dataclass
class Row:
    label: str
    source: str  # invoice | order | stock
    quantity: Decimal
    unit: str
    amount: Decimal | None
    order_id: uuid.UUID | None = None
    order_number: str | None = None


@dataclass
class Costs:
    gross: bool
    value: Decimal
    extras: Decimal = ZERO
    rows: list[Row] = field(default_factory=list)

    @property
    def material(self) -> Decimal:
        return sum((r.amount or ZERO for r in self.rows), ZERO)

    @property
    def total(self) -> Decimal:
        return self.material + self.extras


def _cent(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


async def of_sales_order(session: AsyncSession, info) -> Costs:
    """`info`: `OrderInfo` des Moduls Aufträge mit Positionen."""
    gross = info.small_business
    costs = Costs(gross, info.total_gross if gross else info.total_net)
    covered = await _ordered(session, info.id, costs)
    await _from_stock(session, info, covered, costs)
    return costs


async def _ordered(
    session: AsyncSession, sales_order_id: uuid.UUID, costs: Costs
) -> dict[uuid.UUID, Decimal]:
    """Bestellte Ware für den Auftrag; Rückgabe: Menge je Artikel."""
    ids = set(
        await session.scalars(
            select(PurchaseOrderLine.order_id)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
            .where(
                PurchaseOrderLine.sales_order_id == sales_order_id,
                PurchaseOrder.status.in_(invoices.PLACED),
            )
        )
    )
    covered: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    if not ids:
        return covered
    bundle = await invoices.load(session, order_ids=list(ids), booked_only=True)
    shares = extras_share(bundle.result)
    own = [
        (o, x)
        for o in bundle.orders
        if o.id in ids
        for x in o.lines
        if x.sales_order_id == sales_order_id
    ]
    products = await service.products_by_id(session, [x.item_id for _o, x in own if x.item_id])
    extras = ZERO
    for order, line in own:
        quantity = amount = ZERO
        for i, e in enumerate(bundle.result.entries):
            if e.line_id != line.id:
                continue
            quantity += e.quantity
            amount += e.gross if costs.gross else e.net
            extras += shares[i][1 if costs.gross else 0]
        # Abgeschlossen: Der Rest kommt nicht mehr
        expected = line.received if order.status == "received" else line.quantity
        rest = max(expected - quantity, ZERO)
        if line.item_id is not None:
            covered[line.item_id] += max(quantity, ZERO) + rest
        if quantity or amount:
            costs.rows.append(
                Row(
                    line.name, "invoice", quantity, line.unit, _cent(amount), order.id, order.number
                )
            )
        if rest > 0:
            price = line.price_net
            if price is not None and costs.gross:
                item = products.get(line.item_id) if line.item_id else None
                price = price * (1 + (item.tax_rate if item else DEFAULT_TAX) / 100)
            costs.rows.append(
                Row(
                    line.name,
                    "order",
                    rest,
                    line.unit,
                    _cent(rest * price) if price is not None else None,
                    order.id,
                    order.number,
                )
            )
    costs.extras = _cent(extras)
    return covered


async def _from_stock(session: AsyncSession, info, covered: dict, costs: Costs) -> None:
    """Material, das nicht für den Auftrag bestellt wurde, zum letzten Einkaufspreis."""
    demand: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for line in info.lines:
        if line.kind == "item" and line.item_id is not None and line.quantity > 0:
            demand[line.item_id] += line.quantity
    if _production is not None and await core_api.module_active(session, "produktion"):
        for p in await _production.production_for(session, info.id):
            demand[p.product_item_id] -= p.quantity
            for item_id, quantity in p.materials.items():
                demand[item_id] += quantity
    products = await service.products_by_id(session, list(demand))
    for item_id, quantity in demand.items():
        item = products.get(item_id)
        rest = quantity - covered.get(item_id, ZERO)
        if item is None or item.kind != "product" or rest <= 0:
            continue
        price = item.purchase_price_net
        if price is not None and costs.gross:
            price = price * (1 + item.tax_rate / 100)
        costs.rows.append(
            Row(
                item.display_name,
                "stock",
                rest,
                item.unit,
                _cent(rest * price) if price is not None else None,
            )
        )
