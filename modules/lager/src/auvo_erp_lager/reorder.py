"""Bedarf: was nachbestellt werden muss (Bestellvorschlag, seit 0.72 auch für Bestellungen).

Gemessen wird der verfügbare Bestand (Bestand − Reservierungen) gegen den Mindestbestand. Ohne
Mindestbestand zählt ein Artikel nur, wenn mehr reserviert ist als da ist (offene Aufträge,
Produktion). Was schon bestellt ist oder in einem Entwurf steht, wird abgezogen.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from auvo_erp_artikel import public as artikel
from sqlalchemy.ext.asyncio import AsyncSession

from . import orders, purchases, service
from .service import ZERO, Settings


@dataclass(frozen=True)
class Need:
    item: artikel.ItemInfo
    stock: Decimal
    reserved: Decimal
    min_stock: Decimal | None
    on_order: purchases.OnOrder
    reservations: tuple[orders.Reservation, ...]
    suppliers: tuple[artikel.SupplierInfo, ...]

    @property
    def available(self) -> Decimal:
        return self.stock - self.reserved

    @property
    def missing(self) -> Decimal:
        """Fehlmenge ohne das, was schon bestellt ist (nie negativ)."""
        return max((self.min_stock or ZERO) - self.available - self.on_order.total, ZERO)


async def needs(session: AsyncSession) -> list[Need]:
    """Artikel unter Mindestbestand oder mit mehr Reservierungen als Bestand, auch wenn die
    Fehlmenge schon bestellt ist (`missing` = 0)."""
    config = await service.settings_of(session)
    stock = await service.all_stock(session)
    found = await orders.reservations(session)
    reserved = orders.reserved_sum(found)
    ids: list[uuid.UUID] = []
    for item_id in {*config, *reserved}:
        c = config.get(item_id, Settings())
        if not c.tracked:
            continue
        available = stock.get(item_id, ZERO) - reserved.get(item_id, ZERO)
        if c.min_stock is not None:
            if available < c.min_stock:
                ids.append(item_id)
        elif reserved.get(item_id, ZERO) > 0 and available < 0:
            ids.append(item_id)
    infos: dict[uuid.UUID, artikel.ItemInfo] = {}
    for start in range(0, len(ids), 500):
        part = ids[start : start + 500]
        infos |= await service.products_by_id(session, part, include_archived=False)
    offers = await artikel.suppliers_for(session, list(infos))
    ordered = await purchases.on_order(session, list(infos))
    return [
        Need(
            item=info,
            stock=stock.get(item_id, ZERO),
            reserved=reserved.get(item_id, ZERO),
            min_stock=config.get(item_id, Settings()).min_stock,
            on_order=ordered.get(item_id, purchases.OnOrder()),
            reservations=tuple(found.get(item_id, [])),
            suppliers=tuple(offers.get(item_id, [])),
        )
        for item_id, info in infos.items()
    ]
