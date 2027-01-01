"""Anbindung an das Modul Lager (optional): Bedarf, bestellte Mengen, Wareneingang.

Ein Wareneingang gehört im Lager zu höchstens einer Bestellung. Gelieferte Mengen werden je
Artikel summiert und der Reihe nach auf die Positionen verteilt; was über die Bestellung hinaus
kommt, steht bei der letzten Position des Artikels.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import PurchaseOrder, PurchaseOrderLine

try:
    from auvo_erp_lager import public as _lager
except ImportError:  # Modul Lager nicht installiert
    _lager = None

ZERO = Decimal(0)
OPEN = ("ordered", "partial")


def installed() -> bool:
    return _lager is not None and hasattr(_lager, "register_purchase_source")


async def api(session: AsyncSession):
    """Schnittstelle des Lagers, wenn installiert und im Mandanten aktiv."""
    if not installed() or not await core_api.module_active(session, "lager"):
        return None
    return _lager


def allocate(lines: Sequence[PurchaseOrderLine], received: dict[uuid.UUID, Decimal]) -> None:
    """Gelieferte Mengen je Artikel auf die Positionen verteilen."""
    rest = dict(received)
    last: dict[uuid.UUID, PurchaseOrderLine] = {}
    for line in lines:
        if line.item_id is None:
            continue
        need = max(line.quantity - line.received_manual, ZERO)
        line.received_stock = min(rest.get(line.item_id, ZERO), need)
        rest[line.item_id] = rest.get(line.item_id, ZERO) - line.received_stock
        last[line.item_id] = line
    for item_id, line in last.items():
        line.received_stock += rest[item_id]


async def sync_received(session: AsyncSession, order: PurchaseOrder) -> None:
    """Gelieferte Mengen aus den gebuchten Wareneingängen neu bestimmen."""
    lager = await api(session)
    if lager is None:
        return
    received: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for receipt in await lager.receipts_of_order(session, order.id):
        if receipt.status == "booked":
            for item_id, quantity in receipt.items:
                received[item_id] += quantity
    allocate(order.lines, received)


class Source:
    """Anschluss im Lager (`register_purchase_source`)."""

    async def open_quantities(
        self, session: AsyncSession, item_ids: Sequence[uuid.UUID] | None
    ) -> dict:
        assert _lager is not None
        still_open = func.greatest(
            PurchaseOrderLine.quantity
            - PurchaseOrderLine.received_stock
            - PurchaseOrderLine.received_manual,
            0,
        )
        stmt = (
            select(PurchaseOrderLine.item_id, PurchaseOrder.status, func.sum(still_open))
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
            .where(
                PurchaseOrder.status.in_(("draft", *OPEN)), PurchaseOrderLine.item_id.is_not(None)
            )
            .group_by(PurchaseOrderLine.item_id, PurchaseOrder.status)
        )
        if item_ids is not None:
            stmt = stmt.where(PurchaseOrderLine.item_id.in_(list(item_ids)))
        ordered: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        draft: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        for item_id, status, quantity in (await session.execute(stmt)).all():
            (draft if status == "draft" else ordered)[item_id] += quantity
        return {i: _lager.OnOrder(ordered[i], draft[i]) for i in {*ordered, *draft}}

    async def receipt_changed(self, session: AsyncSession, order_id: uuid.UUID) -> None:
        from . import service

        order = await session.get(PurchaseOrder, order_id)
        if order is not None:
            await service.sync(session, order)
