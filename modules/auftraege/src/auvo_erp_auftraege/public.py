"""Öffentliche Schnittstelle für andere Module (z. B. Rechnungen aus Aufträgen, Lager).

Für das Lager (seit 0.5): Haken bei Änderungen (`register_order_hook`, siehe `hooks.py`),
`OrderInfo.delivery_notes` und `open_order_items` (Artikelmengen offener Aufträge). Seit 0.84 mit
Teillieferungen: `OrderLineInfo.delivered`, `OrderInfo.by_quantity` und `rest`.

Stabil innerhalb einer Hauptversion. Beträge brutto, Steuer herausgerechnet. Funktionen, die
etwas ändern, speichern nicht selbst (Transaktion des Aufrufers).
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import invoicing
from .deliveries import DeliveryState, load_state, load_states
from .hooks import OrderHook, register_order_hook, unregister_order_hook
from .models import DeliveryLine, Order, OrderDocument, OrderLine

__all__ = [
    "OpenOrderItems",
    "OrderHook",
    "OrderInfo",
    "OrderLineInfo",
    "get_order",
    "list_orders",
    "open_order_items",
    "confirm_order",
    "create_order",
    "orders_for_party",
    "remove_order",
    "register_order_hook",
    "set_invoiced",
    "set_invoiced_quantities",
    "DeliveryInfo",
    "order_deliveries",
    "uninvoiced_count",
    "unregister_order_hook",
]

ENTITY = "auftraege.order"


@dataclass(frozen=True)
class OrderLineInfo:
    position: int
    kind: str  # item | free | text | heading | subtotal
    item_id: uuid.UUID | None
    item_number: str | None
    name: str | None
    description: str | None
    quantity: Decimal
    unit: str | None
    unit_price_gross: Decimal
    discount_percent: Decimal
    tax_rate: Decimal
    total_gross: Decimal | None
    # laut Lieferscheinen (seit 0.84; nur bei get_order und Haken)
    delivered: Decimal = Decimal(0)
    is_service: bool = False  # seit 0.96
    id: uuid.UUID | None = None  # Position im Auftrag (seit 0.100)
    invoiced: Decimal = Decimal(0)  # laut festgeschriebenen Teilrechnungen (seit 0.100)


@dataclass(frozen=True)
class OrderInfo:
    id: uuid.UUID
    number: str | None  # None bei Entwürfen
    status: str  # draft | confirmed | in_progress | done | cancelled
    party_id: uuid.UUID
    contact_id: uuid.UUID | None
    order_date: date
    delivery_date: date | None
    customer_reference: str | None
    delivery_address: str | None
    subject: str | None
    discount_percent: Decimal
    total_gross: Decimal
    total_net: Decimal
    total_vat: Decimal
    small_business: bool
    quote_id: uuid.UUID | None
    invoiced_at: datetime | None
    lines: tuple[OrderLineInfo, ...] = ()
    # Zahl der gültigen Lieferscheine (seit 0.5; nur bei get_order und Haken)
    delivery_notes: int = 0
    # Lieferscheine mit Mengen (seit 0.84): Es zählt `OrderLineInfo.delivered`. False: kein
    # Lieferschein oder einer von vor 0.84, der für den ganzen Auftrag steht
    by_quantity: bool = False
    # erledigt mit offenem Rest: „delivered“ (gilt als geliefert) oder „dropped“ (entfällt)
    rest: str | None = None
    # ohne Umsatzsteuer (seit 0.96): eu | export | reverse | exempt (mit Grund); die
    # Einzelpreise bleiben brutto mit ihrem Satz, die Summen sind netto
    tax_case: str | None = None
    tax_reason: str | None = None


def _info(o: Order, with_lines: bool, deliveries: DeliveryState | None = None) -> OrderInfo:
    state = deliveries or DeliveryState()
    lines = tuple(
        OrderLineInfo(
            position=ln.position,
            kind=ln.kind,
            item_id=ln.item_id,
            item_number=ln.item_number,
            name=ln.name,
            description=ln.description,
            quantity=ln.quantity,
            unit=ln.unit,
            unit_price_gross=ln.unit_price_gross,
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
            total_gross=ln.total_gross,
            is_service=ln.is_service,
            delivered=state.delivered(ln),
            id=ln.id,
            invoiced=ln.invoiced or Decimal(0),
        )
        for ln in (o.lines if with_lines else ())
    )
    return OrderInfo(
        id=o.id,
        number=o.number,
        status=o.status,
        party_id=o.party_id,
        contact_id=o.contact_id,
        order_date=o.order_date,
        delivery_date=o.delivery_date,
        customer_reference=o.customer_reference,
        delivery_address=o.delivery_address,
        subject=o.subject,
        discount_percent=o.discount_percent,
        total_gross=o.total_gross,
        total_net=o.total_net,
        total_vat=o.total_vat,
        small_business=o.small_business,
        tax_case=o.tax_case,
        tax_reason=o.tax_reason,
        quote_id=o.quote_id,
        invoiced_at=o.invoiced_at,
        lines=lines,
        delivery_notes=state.notes,
        by_quantity=state.numbered > 0,
        rest=o.rest,
    )


async def _get(session: AsyncSession, order_id: uuid.UUID, lock: bool = False) -> Order | None:
    stmt = select(Order).where(Order.id == order_id).options(selectinload(Order.lines))
    if lock:
        stmt = stmt.with_for_update(of=Order).execution_options(populate_existing=True)
    return await session.scalar(stmt)


async def get_order(
    session: AsyncSession, order_id: uuid.UUID, *, lock: bool = False
) -> OrderInfo | None:
    """Auftrag mit Positionen; `lock` sperrt ihn bis zum Ende der Transaktion (seit 0.100)."""
    o = await _get(session, order_id, lock)
    if o is None:
        return None
    return _info(o, with_lines=True, deliveries=await load_state(session, o.id))


async def list_orders(
    session: AsyncSession,
    *,
    q: str = "",
    ids: list[uuid.UUID] | None = None,
    statuses: tuple[str, ...] | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: int | None = 50,
) -> list[OrderInfo]:
    """Aufträge ohne Positionen, neueste zuerst (seit 0.74), z. B. für eine Auswahl. `q` sucht
    wie die Liste der Aufträge, `since` und `until` gelten für das Auftragsdatum."""
    from .search import matches

    stmt = select(Order).order_by(Order.order_date.desc(), Order.created_at.desc()).limit(limit)
    if q.strip():
        stmt = stmt.where(await matches(session, q))
    if ids is not None:
        stmt = stmt.where(Order.id.in_(ids))
    if statuses is not None:
        stmt = stmt.where(Order.status.in_(statuses))
    if since is not None:
        stmt = stmt.where(Order.order_date >= since)
    if until is not None:
        stmt = stmt.where(Order.order_date <= until)
    return [_info(o, with_lines=False) for o in await session.scalars(stmt)]


@dataclass(frozen=True)
class OpenOrderItems:
    """Artikelmengen eines bestätigten oder laufenden Auftrags (Positionen der Art „item“,
    je Artikel zusammengefasst)."""

    order_id: uuid.UUID
    number: str | None
    status: str  # confirmed | in_progress
    delivery_date: date | None
    delivery_notes: int
    items: dict[uuid.UUID, Decimal]
    by_quantity: bool = False  # Lieferscheine mit Mengen, siehe OrderInfo (seit 0.84)
    # davon noch nicht geliefert (seit 0.84)
    open_items: dict[uuid.UUID, Decimal] = field(default_factory=dict)


async def open_order_items(
    session: AsyncSession, item_ids: list[uuid.UUID] | None = None
) -> list[OpenOrderItems]:
    """Bestätigte und laufende Aufträge mit ihren Artikelmengen (z. B. für Reservierungen im
    Lager), nach Liefertermin. `item_ids`: nur Aufträge mit diesen Artikeln."""
    stmt = (
        select(Order.id, Order.number, Order.status, Order.delivery_date, OrderLine.item_id)
        .add_columns(func.sum(OrderLine.quantity))
        .join(OrderLine, OrderLine.order_id == Order.id)
        .where(
            Order.status.in_(("confirmed", "in_progress")),
            OrderLine.kind == "item",
            OrderLine.item_id.is_not(None),
        )
        .group_by(Order.id, Order.number, Order.status, Order.delivery_date, OrderLine.item_id)
    )
    if item_ids is not None:
        if not item_ids:
            return []
        stmt = stmt.where(OrderLine.item_id.in_(item_ids))
    found: dict[uuid.UUID, OpenOrderItems] = {}
    for oid, number, status, delivery_date, item_id, qty in (await session.execute(stmt)).all():
        if oid not in found:
            found[oid] = OpenOrderItems(oid, number, status, delivery_date, 0, {})
        found[oid].items[item_id] = Decimal(qty)
    if not found:
        return []
    states = await load_states(session, found)
    delivered: dict[uuid.UUID, dict] = defaultdict(lambda: defaultdict(Decimal))
    partly = [i for i, state in states.items() if state.quantities]
    if partly:
        rows = await session.execute(
            select(OrderLine.order_id, OrderLine.id, OrderLine.item_id).where(
                OrderLine.order_id.in_(partly), OrderLine.kind == "item"
            )
        )
        for oid, line_id, item_id in rows.all():
            delivered[oid][item_id] += states[oid].quantities.get(line_id, Decimal(0))
    result = [
        replace(
            o,
            delivery_notes=states[o.order_id].notes,
            by_quantity=states[o.order_id].numbered > 0,
            open_items={i: q - delivered[o.order_id][i] for i, q in o.items.items()},
        )
        for o in found.values()
    ]
    return sorted(result, key=lambda o: (o.delivery_date is None, o.delivery_date, o.number or ""))


async def orders_for_party(
    session: AsyncSession, party_id: uuid.UUID, *, include_cancelled: bool = False
) -> list[OrderInfo]:
    """Bestätigte Aufträge eines Kunden (ohne Entwürfe), neueste zuerst, ohne Positionen."""
    stmt = select(Order).where(Order.party_id == party_id, Order.status != "draft")
    if not include_cancelled:
        stmt = stmt.where(Order.status != "cancelled")
    stmt = stmt.order_by(Order.order_date.desc(), Order.created_at.desc())
    return [_info(o, with_lines=False) for o in await session.scalars(stmt)]


async def set_invoiced(session: AsyncSession, order_id: uuid.UUID, invoiced: bool = True) -> None:
    """Als abgerechnet markieren (oder zurücknehmen, z. B. bei Storno der Rechnung).
    Nur bestätigte, laufende oder erledigte Aufträge; sonst ValueError."""
    o = await _get(session, order_id)
    if o is None:
        raise LookupError(f"Auftrag {order_id} nicht gefunden")
    if o.status not in ("confirmed", "in_progress", "done"):
        raise ValueError("Nur bestätigte Aufträge lassen sich abrechnen")
    if invoiced == (o.invoiced_at is not None):
        return
    o.invoiced_at = datetime.now(UTC) if invoiced else None
    core_api.record_event(
        session,
        action="auftraege.order.invoiced" if invoiced else "auftraege.order.uninvoiced",
        summary=f"Auftrag {o.number} "
        + ("als abgerechnet markiert" if invoiced else "nicht mehr abgerechnet"),
        entity_type=ENTITY,
        entity_id=o.id,
    )


@dataclass(frozen=True)
class DeliveryInfo:
    """Gültiger Lieferschein mit Mengen (seit 0.100)."""

    id: uuid.UUID
    number: str
    day: date
    quantities: dict[uuid.UUID, Decimal]  # Position → Menge


async def order_deliveries(session: AsyncSession, order_id: uuid.UUID) -> list[DeliveryInfo]:
    """Nicht stornierte Lieferscheine mit Nummer, älteste zuerst (seit 0.100)."""
    rows = await session.execute(
        select(OrderDocument, DeliveryLine.line_id, DeliveryLine.quantity)
        .join(DeliveryLine, DeliveryLine.document_id == OrderDocument.id)
        .where(
            OrderDocument.order_id == order_id,
            OrderDocument.number.is_not(None),
            OrderDocument.cancelled_at.is_(None),
            DeliveryLine.line_id.is_not(None),
        )
        .order_by(OrderDocument.delivery_date, OrderDocument.revision, DeliveryLine.position)
    )
    found: dict[uuid.UUID, DeliveryInfo] = {}
    for doc, line_id, quantity in rows:
        if doc.id not in found:
            day = doc.delivery_date or doc.created_at.astimezone().date()
            found[doc.id] = DeliveryInfo(doc.id, doc.number, day, {})
        found[doc.id].quantities[line_id] = Decimal(quantity)
    return list(found.values())


async def set_invoiced_quantities(
    session: AsyncSession, order_id: uuid.UUID, quantities: dict[uuid.UUID, Decimal]
) -> None:
    """Berechnete Mengen aller Positionen laut festgeschriebenen Teilrechnungen setzen (seit
    0.100). Bleibt nichts offen, gilt der Auftrag als abgerechnet, sonst nicht (mehr)."""
    o = await _get(session, order_id)
    if o is None:
        raise LookupError(f"Auftrag {order_id} nicht gefunden")
    if o.status not in ("confirmed", "in_progress", "done"):
        raise ValueError("Nur bestätigte Aufträge lassen sich abrechnen")
    for line in o.lines:
        line.invoiced = quantities.get(line.id, Decimal(0))
    if invoicing.started(o):
        invoicing.settle(o, await load_state(session, o.id))
    else:
        o.invoiced_at = None
    word = "abgerechnet" if o.invoiced_at else "teilweise abgerechnet"
    core_api.record_event(
        session,
        action="auftraege.order.partly_invoiced",
        summary=f"Auftrag {o.number} {word if invoicing.started(o) else 'nicht mehr abgerechnet'}",
        entity_type=ENTITY,
        entity_id=o.id,
    )


async def create_order(
    session: AsyncSession,
    settings,
    *,
    party_id: uuid.UUID,
    lines: list[dict],
    order_date: date | None = None,
    delivery_date: date | None = None,
    customer_reference: str | None = None,
    subject: str | None = None,
    delivery_address: str | None = None,
    discount_percent: Decimal = Decimal(0),
    user_id: uuid.UUID | None = None,
    confirm: bool = False,
) -> OrderInfo:
    """Auftrag anlegen (seit 0.48, für den Shop-Abgleich); optional gleich bestätigen.

    `lines` sind dictionaries wie die Positions-Eingabe der API (`kind`, `item_id`, `quantity`,
    `unit_price_gross`, …). Bestätigen vergibt die Nummer, speichert die Auftragsbestätigung und
    meldet die Änderung an die Haken (z. B. Lager-Reservierung). Ohne Commit; bei einem Fehler
    der Vorlage rollt der Aufrufer die Transaktion zurück (Nummer geht verloren).
    """
    from . import service as _service
    from .schemas import LineIn

    await _service.check_party(session, party_id, None)
    order = Order(
        party_id=party_id,
        order_date=order_date or _service.today(),
        delivery_date=delivery_date,
        customer_reference=customer_reference,
        subject=subject,
        delivery_address=delivery_address,
        discount_percent=discount_percent,
        custom={},
        created_by=user_id,
        status="draft",
    )
    order.lines = await _service.build_lines(session, [LineIn(**line) for line in lines])
    await _service.recalc(session, order)
    session.add(order)
    await session.flush()
    if confirm:
        return await confirm_order(session, settings, order.id, user_id=user_id)
    return _info(order, with_lines=True)


async def confirm_order(
    session: AsyncSession, settings, order_id: uuid.UUID, *, user_id: uuid.UUID | None = None
) -> OrderInfo:
    """Entwurf bestätigen (seit 0.49): Nummer, Auftragsbestätigung als PDF, Haken (z. B.
    Lager-Reservierung). Ohne Commit; ValueError, wenn das nicht geht (Aufrufer rollt zurück,
    die Nummer geht dann verloren)."""
    from . import hooks as _hooks
    from . import service as _service

    order = await session.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(selectinload(Order.lines), selectinload(Order.documents))
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise ValueError("Auftrag nicht gefunden")
    if order.status != "draft":
        raise ValueError("Nur Entwürfe lassen sich bestätigen")
    if not any(line.kind in _service.PRICED for line in order.lines):
        raise ValueError("Auftrag ohne Positionen")
    order.number = await core_api.issue_number(session, _service.NUMBER_RANGE)
    order.status = "confirmed"
    order.confirmed_at = datetime.now(UTC)
    try:
        await _service.store_document(session, settings, order, "confirmation", user_id)
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise ValueError(str(exc)) from exc
    core_api.record_event(
        session,
        action="auftraege.order.confirmed",
        summary=f"Auftrag {order.number} bestätigt",
        entity_type=ENTITY,
        entity_id=order.id,
    )
    await _hooks.notify(session, order, "status")
    await session.flush()
    return _info(order, with_lines=True, deliveries=await load_state(session, order.id))


async def remove_order(session: AsyncSession, order_id: uuid.UUID) -> str:
    """Auftrag endgültig entfernen (seit 0.52, für Testbestellungen aus dem Shop): auch
    bestätigte, mit Positionen, Auftragsbestätigungen und Lieferscheinen samt PDF. Vorher
    entfernen die Haken ihre Daten (Lager: Reservierung und Bewegungen, braucht die Rolle der
    Tabelleneigentümerin). Abgerechnete Aufträge nie (ValueError); ob Rechnungen auf den Auftrag
    verweisen, prüft der Aufrufer. Die Nummer bleibt verbraucht. Ohne Commit; Rückgabe: Nummer
    bzw. „Entwurf“ für das Protokoll."""
    from . import hooks as _hooks
    from .files import remove_all

    order = await session.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(selectinload(Order.lines), selectinload(Order.documents))
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise LookupError(f"Auftrag {order_id} nicht gefunden")
    if order.invoiced_at is not None:
        raise ValueError(f"Auftrag {order.number} ist abgerechnet und bleibt")
    if invoicing.started(order):
        raise ValueError(f"Auftrag {order.number} ist teilweise abgerechnet und bleibt")
    label = order.number or "Entwurf"
    await _hooks.notify(session, order, "deleted")
    file_ids = [d.file_id for d in order.documents]
    for doc in order.documents:
        await session.delete(doc)
    await session.flush()
    for file_id in file_ids:
        try:
            async with session.begin_nested():
                await core_api.delete_file(session, file_id)
        except IntegrityError:
            pass  # noch verwendet, z. B. als Anhang einer gesendeten Mail
    await remove_all(session, order.id)
    await session.delete(order)
    await session.flush()
    core_api.record_event(
        session,
        action="auftraege.order.removed",
        summary=f"Auftrag {label} endgültig entfernt",
        entity_type=ENTITY,
        entity_id=order_id,
    )
    return label


async def uninvoiced_count(session: AsyncSession, until: date) -> int:
    """Erledigte, noch nicht abgerechnete Aufträge mit Datum bis `until` (seit 0.69)."""
    return await session.scalar(
        select(func.count())
        .select_from(Order)
        .where(Order.status == "done", Order.invoiced_at.is_(None), Order.order_date <= until)
    )
