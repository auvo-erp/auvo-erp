"""Anbindung an das Modul Aufträge (optional): Was fehlt für einen Auftrag, was ist bestellt?"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import stock
from .models import PurchaseOrder, PurchaseOrderLine

try:
    from auvo_erp_auftraege import public as _orders
except ImportError:  # Modul Aufträge nicht installiert
    _orders = None

ZERO = Decimal(0)
ACTIVE = ("draft", "confirmed", "in_progress")


async def api(session: AsyncSession):
    if _orders is None or not await core_api.module_active(session, "auftraege"):
        return None
    return _orders


async def number_of(session: AsyncSession, order_id: uuid.UUID) -> str | None:
    """Nummer eines Auftrags („Entwurf“ ohne Nummer); None, wenn es ihn nicht gibt."""
    orders = await api(session)
    info = await orders.get_order(session, order_id) if orders else None
    return (info.number or "Entwurf") if info else None


@dataclass(frozen=True)
class SalesNeed:
    item: artikel.ItemInfo
    quantity: Decimal  # im Auftrag
    available: Decimal | None  # für diesen Auftrag frei; None: kein Bestand geführt
    ordered: Decimal  # für diesen Auftrag bestellt oder im Entwurf
    missing: Decimal
    suppliers: tuple[artikel.SupplierInfo, ...]


async def needs(session: AsyncSession, info) -> list[SalesNeed]:
    """Bestellbare Artikel eines Auftrags mit der Menge, die noch zu bestellen ist.

    Mit geführtem Bestand fehlt, was der freie Bestand und noch offene Bestellungen für diesen
    Auftrag nicht decken. Ohne Bestandsführung zählt alles, was für den Auftrag bestellt wurde."""
    wanted: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    delivered: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for line in info.lines:
        if line.kind == "item" and line.item_id is not None and line.quantity > 0:
            wanted[line.item_id] += line.quantity
            delivered[line.item_id] += line.delivered
    products, _ = (
        await artikel.list_products(
            session, ids=list(wanted), include_archived=True, limit=len(wanted)
        )
        if wanted
        else ([], 0)
    )
    products = [p for p in products if p.can_order]
    ids = [p.id for p in products]
    if not ids:
        return []
    total: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    still_open: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    rows = await session.execute(
        select(PurchaseOrderLine, PurchaseOrder.status)
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
        .where(
            PurchaseOrderLine.sales_order_id == info.id,
            PurchaseOrderLine.item_id.in_(ids),
            PurchaseOrder.status != "cancelled",
        )
    )
    for line, status in rows.all():
        if status == "received":  # abgeschlossen: der Rest kommt nicht mehr
            total[line.item_id] += min(line.received, line.quantity)
        else:
            total[line.item_id] += line.quantity
            still_open[line.item_id] += line.open
    lager = await stock.api(session)
    levels = await lager.stock(session, ids) if lager else {}
    held = await lager.reservations(session, ids) if lager else {}
    offers = await artikel.suppliers_for(session, ids)
    result = []
    for p in products:
        quantity = wanted[p.id]
        level = levels.get(p.id)
        available = None
        ordered = total[p.id]
        if level is not None and level.tracked:
            own = sum((r.quantity for r in held.get(p.id, []) if r.order_id == info.id), ZERO)
            available = level.available + own
            ordered = still_open[p.id]
            # bestätigt, aber nicht reserviert: die Ware ist schon ausgebucht
            if info.status != "draft" and own == 0:
                missing = ZERO
            else:
                rest = quantity - delivered[p.id]  # Teillieferungen sind schon ausgebucht
                missing = max(rest - max(available, ZERO) - ordered, ZERO)
        else:
            missing = max(quantity - ordered, ZERO)
        if info.status not in ACTIVE:
            missing = ZERO
        result.append(
            SalesNeed(p, quantity, available, ordered, missing, tuple(offers.get(p.id, [])))
        )
    order = {item_id: i for i, item_id in enumerate(wanted)}
    return sorted(result, key=lambda n: order[n.item.id])
