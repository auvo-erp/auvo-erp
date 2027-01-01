"""Aufträge im Lager (seit 0.2): Reservierung und Abgang über den Haken des Moduls Aufträge.

Aufträge ist optional. Ist es installiert, meldet `LagerModul.register` den Haken an; er
greift nur, wo das Lager aktiv ist (prüft Aufträge). Regeln:

- Bestätigte und laufende Aufträge **reservieren** ihre Artikelpositionen, solange nichts
  ausgebucht ist (berechnet, keine Bewegung).
- **Abgang** mit jedem Lieferschein über dessen Mengen (seit 0.84), der Rest bleibt
  reserviert; sonst spätestens beim Abschluss („erledigt“) alles, was nicht entfällt.
- **Jede Änderung gleicht sofort ab:** Soll = `target()` (bei Storno 0), gebucht wird die
  Differenz zu den bisherigen Bewegungen des Auftrags. So kann nichts doppelt gebucht werden,
  und jedes Ereignis darf beliebig oft kommen.
- Ohne Lieferschein erledigt und wieder geöffnet bleibt die Ware ausgebucht; erst ein Storno
  bucht sie zurück. Mit Lieferscheinen zählt nach dem Öffnen wieder nur das Gelieferte.
- Lieferscheine von vor Aufträge 0.84 haben keine Mengen und stehen für den ganzen Auftrag.
- Aufträge mit einem Lieferschein, den das Lager nicht mitbekommen hat (von vor Lager 0.2
  oder bei abgeschaltetem Lager), werden nie ausgebucht (`exempt`) und reservieren nichts.
- Nur lagerfähige, geführte Artikel; Leistungen und freie Positionen zählen nicht.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import service
from .models import LagerMovement, LagerOrder
from .service import ZERO, Settings

try:
    from auvo_erp_auftraege import public as _orders
except ImportError:  # Modul Aufträge nicht installiert
    _orders = None

SOURCE = "auftraege.order"
OPEN = ("confirmed", "in_progress")


def installed() -> bool:
    return _orders is not None and hasattr(_orders, "register_order_hook")


async def api(session: AsyncSession):
    """Schnittstelle der Aufträge, wenn installiert (ab 0.5) und im Mandanten aktiv."""
    if not installed() or not await core_api.module_active(session, "auftraege"):
        return None
    return _orders


def wanted(order) -> dict[uuid.UUID, Decimal]:
    """Artikelmengen eines Auftrags (OrderInfo), je Artikel zusammengefasst."""
    result: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for line in order.lines:
        if line.kind == "item" and line.item_id is not None:
            result[line.item_id] += Decimal(line.quantity)
    return dict(result)


def target(order) -> dict[uuid.UUID, Decimal]:
    """Artikelmengen, die für einen Auftrag ausgebucht sein sollen, sobald er Ware abgibt."""
    if order.status == "cancelled":
        return {}
    if not order.by_quantity or (order.status == "done" and order.rest != "dropped"):
        return wanted(order)
    result: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for line in order.lines:
        if line.kind == "item" and line.item_id is not None:
            result[line.item_id] += Decimal(line.delivered)
    return dict(result)


async def issued_of(session: AsyncSession, order_id: uuid.UUID) -> dict[uuid.UUID, Decimal]:
    """Bisher für den Auftrag ausgebuchte Mengen je Artikel (positiv)."""
    rows = await session.execute(
        select(LagerMovement.item_id, func.sum(LagerMovement.quantity))
        .where(LagerMovement.source == SOURCE, LagerMovement.source_id == order_id)
        .group_by(LagerMovement.item_id)
    )
    return {i: -Decimal(q) for i, q in rows.all()}


async def _considered(session: AsyncSession, ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Artikel, deren Bestand das Lager führt (lagerfähig und geführt)."""
    products = await service.products_by_id(session, ids)
    config = await service.settings_of(session, list(products))
    return {i for i in products if config.get(i, Settings()).tracked}


def _reason(order, event: str, first: bool) -> str:
    """Anlass der Buchung (die Auftragsnummer steht in `source_label`)."""
    if order.status == "cancelled":
        return "Storno des Auftrags"
    if event == "delivery_cancelled":
        return "Lieferschein storniert"
    if order.by_quantity:
        if event == "delivery_note":
            return "Lieferschein"
        if event == "status":
            return "Auftrag erledigt" if order.status == "done" else "Auftrag wieder geöffnet"
        return "Auftrag geändert"
    if first:
        return "Lieferschein" if order.delivery_notes else "Auftrag erledigt"
    if event == "delivery_note":
        return "neuer Lieferschein"
    return "Auftrag geändert"


async def sync_order(
    session: AsyncSession, order, *, event: str, new_delivery_note: bool, user_id=None
) -> list[str]:
    """Auftrag abgleichen (Haken der Aufträge). Rückgabe: Warnungen bei negativem Bestand."""
    if order.status == "draft":
        return []
    state = await session.scalar(select(LagerOrder).where(LagerOrder.order_id == order.id))
    if state is None:
        state = LagerOrder(order_id=order.id, order_number=order.number)
        session.add(state)
    state.order_number = order.number
    fresh = event == "delivery_note" and new_delivery_note and order.delivery_notes == 1
    if state.issued_at is None and order.delivery_notes > 0 and not fresh:
        # Lieferschein, den das Lager nicht mitbekommen hat (vor Lager 0.2 oder Lager
        # abgeschaltet): nicht nachträglich ausbuchen
        state.exempt = True
    if state.exempt:
        await session.flush()
        return []
    first = False
    if state.issued_at is None and (order.delivery_notes > 0 or order.status == "done"):
        if order.status == "cancelled":
            await session.flush()
            return []
        state.issued_at = service.now()
        first = True
    if order.by_quantity and not order.delivery_notes and order.status in OPEN:
        state.issued_at = None  # alle Lieferscheine storniert: alles wieder reserviert
    goal = target(order) if state.issued_at is not None else {}
    issued = await issued_of(session, order.id)
    considered = await _considered(session, set(goal) | set(issued))
    changed: list[uuid.UUID] = []
    for item_id in sorted(considered, key=str):
        diff = goal.get(item_id, ZERO) - issued.get(item_id, ZERO)
        if service.qty(diff) == 0:
            continue
        await service.add_movement(
            session,
            item_id=item_id,
            quantity=-diff,
            kind="issue",
            movement_date=service.today(),
            reason=_reason(order, event, first),
            source=SOURCE,
            source_id=order.id,
            source_label=order.number,
            user_id=user_id,
        )
        changed.append(item_id)
    await session.flush()
    if not changed:
        return []
    stock = await service.stock_of(session, changed)
    negative = [i for i in changed if stock[i] < 0]
    infos = await service.products_by_id(session, negative)
    return [
        service.negative_warning(infos[i].number, infos[i].display_name, stock[i])
        for i in negative
        if i in infos
    ]


async def forget_order(session: AsyncSession, order_id: uuid.UUID) -> int:
    """Auftrag wird endgültig entfernt (seit 0.52, Testbestellungen): seine Bewegungen und
    seinen Stand löschen, als hätte es ihn nie gegeben. Der Bestand ist danach wie vorher.
    Braucht die Rolle der Tabelleneigentümerin (die App darf Bewegungen nicht löschen).
    ValueError, wenn eine Bewegung von Hand storniert wurde. Rückgabe: Zahl der Bewegungen."""
    ids = list(
        await session.scalars(
            select(LagerMovement.id).where(
                LagerMovement.source == SOURCE, LagerMovement.source_id == order_id
            )
        )
    )
    if ids:
        reversed_ = await session.scalar(
            select(func.count())
            .select_from(LagerMovement)
            .where(LagerMovement.reverses_id.in_(ids), LagerMovement.id.not_in(ids))
        )
        if reversed_:
            raise ValueError("Lagerbewegungen des Auftrags wurden von Hand storniert")
        await session.execute(delete(LagerMovement).where(LagerMovement.id.in_(ids)))
    await session.execute(delete(LagerOrder).where(LagerOrder.order_id == order_id))
    await session.flush()
    return len(ids)


class OrderHook:
    """Haken für `auvo_erp_auftraege.public.register_order_hook`."""

    async def order_changed(self, session, order, *, event, new_delivery_note) -> list[str]:
        if event == "deleted":
            await forget_order(session, order.id)
            return []
        return await sync_order(session, order, event=event, new_delivery_note=new_delivery_note)


# ---------- Reservierung ----------


@dataclass(frozen=True)
class Reservation:
    order_id: uuid.UUID
    number: str | None
    delivery_date: date | None
    quantity: Decimal
    # seit 0.48 auch aus anderen Modulen (z. B. Produktion): Art und Pfad in der Oberfläche
    kind: str = "Auftrag"
    link: str | None = None


# Reservierungsquellen anderer Module (seit 0.48): Modul-ID → async fn(session, item_ids)
# -> list[tuple[item_id, Reservation]]; zählt nur, wo das Modul im Mandanten aktiv ist
SOURCES: dict[str, object] = {}


async def sources_active(session: AsyncSession) -> bool:
    """Ist eine angemeldete Reservierungsquelle im Mandanten aktiv?"""
    for module_id in SOURCES:
        if await core_api.module_active(session, module_id):
            return True
    return False


async def _from_sources(
    session: AsyncSession, ids: list[uuid.UUID] | None
) -> list[tuple[uuid.UUID, Reservation]]:
    found: list[tuple[uuid.UUID, Reservation]] = []
    for module_id, fn in SOURCES.items():
        if not await core_api.module_active(session, module_id):
            continue
        for item_id, r in await fn(session, ids):
            if ids is None or item_id in ids:
                found.append((item_id, r))
    return found


async def reservations(
    session: AsyncSession, item_ids: Sequence[uuid.UUID] | None = None
) -> dict[uuid.UUID, list[Reservation]]:
    """Reservierungen je Artikel aus bestätigten und laufenden Aufträgen, soweit noch nichts
    ausgebucht ist (nach einer Teillieferung der Rest), und seit 0.48 aus angemeldeten Quellen
    anderer Module (Produktion)."""
    ids = list(item_ids) if item_ids is not None else None
    if ids is not None and not ids:
        return {}
    result: dict[uuid.UUID, list[Reservation]] = defaultdict(list)
    for item_id, r in await _from_sources(session, ids):
        result[item_id].append(r)
    orders_api = await api(session)
    if orders_api is None:
        return dict(result)
    opened = await orders_api.open_order_items(session, ids)
    if not opened:
        return dict(result)
    states = {
        s.order_id: s
        for s in await session.scalars(
            select(LagerOrder).where(LagerOrder.order_id.in_([o.order_id for o in opened]))
        )
    }
    for o in opened:
        state = states.get(o.order_id)
        if state is not None and state.exempt:
            continue
        issued = state is not None and state.issued_at is not None
        if o.by_quantity:
            if o.delivery_notes and not issued:
                continue  # vom Lager nicht bemerkt: Ware ist schon weg
        elif o.delivery_notes or issued:
            continue  # ganz ausgebucht oder (unbemerkt) schon weg
        for item_id, quantity in o.open_items.items():
            if quantity and (ids is None or item_id in ids):
                result[item_id].append(
                    Reservation(
                        o.order_id,
                        o.number,
                        o.delivery_date,
                        quantity,
                        link=f"/auftraege/{o.order_id}",
                    )
                )
    return dict(result)


def reserved_sum(found: dict[uuid.UUID, list[Reservation]]) -> dict[uuid.UUID, Decimal]:
    return {i: sum((r.quantity for r in rs), ZERO) for i, rs in found.items()}
