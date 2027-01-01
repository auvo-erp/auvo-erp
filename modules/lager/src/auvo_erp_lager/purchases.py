"""Bestellungen bei Lieferanten im Lager (seit 0.72), über einen Anschluss des Moduls Bestellungen.

Bestellungen ist optional. Es meldet sich mit `public.register_purchase_source` an; das Lager
fragt dann, was bestellt und noch nicht da ist, und meldet gebuchte und stornierte
Wareneingänge zurück. Der Bezug (`purchase_order_id`) liegt am Wareneingang, ein Wareneingang
gehört zu höchstens einer Bestellung.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

from .models import LagerReceipt

ZERO = Decimal(0)


@dataclass(frozen=True)
class OnOrder:
    """Noch nicht gelieferte Menge eines Artikels: bestellt und in Entwürfen."""

    ordered: Decimal = ZERO
    draft: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return self.ordered + self.draft


class PurchaseSource(Protocol):
    async def open_quantities(
        self, session: AsyncSession, item_ids: Sequence[uuid.UUID] | None
    ) -> dict[uuid.UUID, OnOrder]: ...

    async def receipt_changed(self, session: AsyncSession, order_id: uuid.UUID) -> None: ...


# Modul-ID → Quelle; zählt nur, wo das Modul im Mandanten aktiv ist
SOURCES: dict[str, PurchaseSource] = {}


async def on_order(
    session: AsyncSession, item_ids: Sequence[uuid.UUID] | None = None
) -> dict[uuid.UUID, OnOrder]:
    """Bestellte, noch nicht gelieferte Mengen je Artikel (None = alle)."""
    result: dict[uuid.UUID, OnOrder] = {}
    for module_id, source in SOURCES.items():
        if not await core_api.module_active(session, module_id):
            continue
        for item_id, found in (await source.open_quantities(session, item_ids)).items():
            old = result.get(item_id, OnOrder())
            result[item_id] = OnOrder(old.ordered + found.ordered, old.draft + found.draft)
    return result


async def notify(session: AsyncSession, receipt: LagerReceipt) -> None:
    """Der Wareneingang zählt jetzt anders für seine Bestellung (gebucht, storniert, zugeordnet)."""
    if receipt.purchase_order_id is not None:
        await session.flush()
        await notify_order(session, receipt.purchase_order_id)


async def notify_order(session: AsyncSession, order_id: uuid.UUID) -> None:
    for module_id, source in SOURCES.items():
        if await core_api.module_active(session, module_id):
            await source.receipt_changed(session, order_id)
