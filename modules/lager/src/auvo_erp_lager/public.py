"""Schnittstelle für andere Module (Aufträge, Produktion, Shopware): Bestand lesen und
Bewegungen buchen. Andere Module importieren nur hieraus, nie die Modelle.

Alle Funktionen arbeiten im Mandanten der Sitzung und committen nicht.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import orders, purchases, reorder, service
from .models import LagerReceipt

__all__ = [
    "invoices_of_orders",
    "StockInfo",
    "stock",
    "book_movement",
    "Reservation",
    "register_reservation_source",
    "reservations",
    "Need",
    "needs",
    "OnOrder",
    "ReceiptInfo",
    "register_purchase_source",
    "create_receipt",
    "receipts_of_order",
    "unlinked_receipts",
    "link_receipt",
]

# Reservierung aus einem anderen Modul (seit 0.48): order_id = ID des Vorgangs im Modul,
# number/delivery_date zur Anzeige, kind z. B. „Produktion“, link = Pfad in der Oberfläche
Reservation = orders.Reservation
# Bedarf und bestellte Mengen (seit 0.72, für das Modul Bestellungen)
Need = reorder.Need
OnOrder = purchases.OnOrder


@dataclass(frozen=True)
class StockInfo:
    item_id: uuid.UUID
    stock: Decimal  # Summe der Bewegungen, kann negativ sein
    min_stock: Decimal | None
    tracked: bool  # False: Bestand wird für diesen Artikel nicht geführt
    bin: str | None
    # offene Aufträge, noch nicht ausgebucht (seit 0.2), und angemeldete Quellen (seit 0.48)
    reserved: Decimal = Decimal(0)

    @property
    def available(self) -> Decimal:
        return self.stock - self.reserved


def register_reservation_source(
    module_id: str,
    fn: Callable[
        [AsyncSession, list[uuid.UUID] | None],
        Awaitable[list[tuple[uuid.UUID, "orders.Reservation"]]],
    ],
) -> None:
    """Reservierungen eines anderen Moduls anmelden (seit 0.48), z. B. Material geplanter
    Produktionsaufträge: `fn(session, item_ids)` liefert (Artikel, Reservation) für die
    gefragten Artikel (None = alle). Gezählt wird nur, wo `module_id` im Mandanten aktiv ist;
    die Reservierungen mindern den verfügbaren Bestand (`StockInfo.available`), zählen beim
    Nachbestellen und stehen auf der Artikelseite. Aufruf in `register` des Moduls."""
    orders.SOURCES[module_id] = fn


async def stock(session: AsyncSession, item_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, StockInfo]:
    """Bestand, Reservierung, Mindestbestand und Lagerplatz je Artikel oder Variante (auch
    ohne Bewegungen)."""
    ids = list(dict.fromkeys(item_ids))
    amounts = await service.stock_of(session, ids)
    config = await service.settings_of(session, ids)
    reserved = orders.reserved_sum(await orders.reservations(session, ids))
    result = {}
    for item_id in ids:
        c = config.get(item_id, service.Settings())
        held = reserved.get(item_id, Decimal(0)) if c.tracked else Decimal(0)
        result[item_id] = StockInfo(item_id, amounts[item_id], c.min_stock, c.tracked, c.bin, held)
    return result


async def book_movement(
    session: AsyncSession,
    *,
    item_id: uuid.UUID,
    quantity: Decimal,
    kind: str,
    movement_date: date,
    reason: str | None = None,
    source: str | None = None,
    source_id: uuid.UUID | None = None,
    source_label: str | None = None,
    user_id: uuid.UUID | None = None,
) -> None:
    """Bestandsbewegung buchen (seit 0.47, für die Produktion): Zugang positiv, Abgang negativ.

    Prüft, dass der Artikel einen Bestand haben kann (Produkt ohne oder mit Variantenführung);
    `source`/`source_id` verweisen auf das buchende Modul/dessen Beleg. Ohne Commit.
    """
    await service.stockable(session, item_id)
    await service.add_movement(
        session,
        item_id=item_id,
        quantity=quantity,
        kind=kind,
        movement_date=movement_date,
        reason=reason,
        source=source,
        source_id=source_id,
        source_label=source_label,
        user_id=user_id,
    )
    await session.flush()


# ---------- Bestellungen bei Lieferanten (seit 0.72) ----------


def register_purchase_source(module_id: str, source: purchases.PurchaseSource) -> None:
    """Bestellwesen anmelden (in `register` des Moduls): `open_quantities(session, item_ids)`
    liefert je Artikel die noch nicht gelieferte Menge (`OnOrder`), `receipt_changed(session,
    order_id)` kommt, wenn ein Wareneingang zu dieser Bestellung gebucht, storniert oder
    zugeordnet wurde. Beides nur, wo `module_id` im Mandanten aktiv ist."""
    purchases.SOURCES[module_id] = source


async def needs(session: AsyncSession) -> list[Need]:
    """Bedarf über alle geführten Artikel: unter Mindestbestand oder mehr reserviert als da."""
    return await reorder.needs(session)


async def reservations(
    session: AsyncSession, item_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[Reservation]]:
    """Reservierungen je Artikel (offene Aufträge und angemeldete Quellen)."""
    return await orders.reservations(session, item_ids)


@dataclass(frozen=True)
class ReceiptInfo:
    id: uuid.UUID
    number: str | None  # None bei Entwürfen
    status: str  # draft | booked | cancelled
    party_id: uuid.UUID | None
    receipt_date: date
    delivery_note: str | None
    purchase_order_id: uuid.UUID | None
    items: tuple[tuple[uuid.UUID, Decimal], ...]  # Artikel und Menge je Position


def _receipt_info(r: LagerReceipt) -> ReceiptInfo:
    return ReceiptInfo(
        r.id,
        r.number,
        r.status,
        r.party_id,
        r.receipt_date,
        r.delivery_note,
        r.purchase_order_id,
        tuple((x.item_id, x.quantity) for x in r.lines),
    )


async def receipts_of_order(session: AsyncSession, order_id: uuid.UUID) -> list[ReceiptInfo]:
    """Wareneingänge einer Bestellung (alle Stände), älteste zuerst."""
    rows = await session.scalars(
        select(LagerReceipt)
        .where(LagerReceipt.purchase_order_id == order_id)
        .order_by(LagerReceipt.receipt_date, LagerReceipt.created_at)
    )
    return [_receipt_info(r) for r in rows]


async def unlinked_receipts(
    session: AsyncSession, party_id: uuid.UUID, *, limit: int = 20
) -> list[ReceiptInfo]:
    """Entwürfe und gebuchte Wareneingänge des Lieferanten ohne Bestellung, neueste zuerst."""
    rows = await session.scalars(
        select(LagerReceipt)
        .where(
            LagerReceipt.party_id == party_id,
            LagerReceipt.purchase_order_id.is_(None),
            LagerReceipt.status != "cancelled",
        )
        .order_by(LagerReceipt.receipt_date.desc(), LagerReceipt.created_at.desc())
        .limit(limit)
    )
    return [_receipt_info(r) for r in rows]


async def link_receipt(
    session: AsyncSession, receipt_id: uuid.UUID, order_id: uuid.UUID | None, number: str | None
) -> ReceiptInfo:
    """Wareneingang einer Bestellung zuordnen oder lösen (`None`); ändert keinen Bestand.
    LookupError, wenn es ihn nicht gibt, ValueError, wenn er storniert ist oder schon zu einer
    anderen Bestellung gehört."""
    receipt = await session.get(LagerReceipt, receipt_id)
    if receipt is None:
        raise LookupError(receipt_id)
    if receipt.status == "cancelled":
        raise ValueError("Der Wareneingang ist storniert")
    if order_id is None:
        await _unlink(session, receipt)
        return _receipt_info(receipt)
    if receipt.purchase_order_id not in (None, order_id):
        raise ValueError("Der Wareneingang gehört schon zu einer anderen Bestellung")
    receipt.purchase_order_id = order_id
    receipt.purchase_order_number = number
    await purchases.notify(session, receipt)
    return _receipt_info(receipt)


async def _unlink(session: AsyncSession, receipt: LagerReceipt) -> None:
    old = receipt.purchase_order_id
    receipt.purchase_order_id = None
    receipt.purchase_order_number = None
    await session.flush()
    if old is not None:
        await purchases.notify_order(session, old)


async def create_receipt(
    session: AsyncSession,
    *,
    party_id: uuid.UUID,
    order_id: uuid.UUID,
    order_number: str | None,
    items: Sequence[tuple[uuid.UUID, Decimal]],
    user_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Wareneingang als Entwurf zu einer Bestellung anlegen, mit heutigem Datum. Gebucht wird
    er im Lager."""
    receipt = LagerReceipt(
        party_id=party_id,
        receipt_date=service.today(),
        purchase_order_id=order_id,
        purchase_order_number=order_number,
        created_by=user_id,
        lines=[],
    )
    session.add(receipt)
    await service.set_lines(session, receipt, [service.LineData(i, q) for i, q in items])
    await session.flush()
    return receipt.id


async def invoices_of_orders(
    session: AsyncSession, order_ids: Sequence[uuid.UUID]
) -> set[tuple[uuid.UUID, uuid.UUID]]:
    """(Bestellung, Eingangsrechnung) aus gültigen Wareneingängen dieser Bestellungen (seit
    0.75)."""
    rows = await session.execute(
        select(LagerReceipt.purchase_order_id, LagerReceipt.invoice_id).where(
            LagerReceipt.purchase_order_id.in_(order_ids),
            LagerReceipt.invoice_id.is_not(None),
            LagerReceipt.status != "cancelled",
        )
    )
    return {(order_id, invoice_id) for order_id, invoice_id in rows}
