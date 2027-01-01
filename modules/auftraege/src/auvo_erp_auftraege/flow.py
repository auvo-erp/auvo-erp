"""Aufträge und Lieferscheine im Belegfluss, offene Enden (seit 0.75)."""

from datetime import timedelta

from auvo_erp import core_api
from auvo_erp_angebote import public as angebote
from sqlalchemy import func, select

from . import deliveries, service
from .models import Order, OrderDocument
from .search import STATUS

KIND = "auftraege.order"
DELIVERY = "auftraege.delivery"
QUOTE = "angebote.quote"
OPEN = ("confirmed", "in_progress")  # noch zu liefern
TONE = {"confirmed": "info", "in_progress": "info", "done": "good", "cancelled": "cancelled"}


async def _docs(session, orders) -> list[core_api.FlowDoc]:
    names = await core_api.party_names(session, [o.party_id for o in orders])
    return [
        core_api.FlowDoc(
            kind=KIND,
            id=o.id,
            label="Auftrag",
            path=f"/auftraege/{o.id}",
            number=o.number,
            subtitle=" · ".join(x for x in (names.get(o.party_id), o.subject) if x),
            day=o.order_date,
            amount=o.total_gross,
            status=STATUS[o.status],
            tone=TONE.get(o.status, "neutral"),
            state="invoiced" if o.invoiced_at else o.status,
            void=o.status == "cancelled",
        )
        for o in orders
    ]


async def load(session, ids) -> list[core_api.FlowDoc]:
    return await _docs(session, list(await session.scalars(select(Order).where(Order.id.in_(ids)))))


async def load_deliveries(session, ids) -> list[core_api.FlowDoc]:
    wanted = select(OrderDocument.order_id).where(OrderDocument.id.in_(ids))
    rows = (
        await session.execute(
            select(OrderDocument, Order.number)
            .join(Order, Order.id == OrderDocument.order_id)
            .where(OrderDocument.order_id.in_(wanted), OrderDocument.kind == "delivery_note")
        )
    ).all()
    partial = set(
        await session.scalars(
            select(Order.id).where(
                Order.id.in_({d.order_id for d, _ in rows}),
                Order.status.in_(OPEN),
                deliveries.partly_delivered(),
            )
        )
    )
    latest = {}
    for d, _number in rows:
        if d.number is None:
            latest[d.order_id] = max(latest.get(d.order_id, 0), d.revision)
    out = []
    for d, number in rows:
        if d.number is not None:
            cancelled = d.cancelled_at is not None
            out.append(
                core_api.FlowDoc(
                    kind=DELIVERY,
                    id=d.id,
                    label="Lieferschein",
                    path=f"/auftraege/{d.order_id}?tab=documents",
                    number=d.number,
                    day=d.delivery_date,
                    status="Storniert" if cancelled else "Erstellt",
                    step_state="Rest offen" if d.order_id in partial and not cancelled else None,
                    tone="cancelled" if cancelled else "good",
                    void=cancelled,
                )
            )
            continue
        old = d.revision < latest[d.order_id]
        status = "Ersetzt" if old else "Gesendet" if d.sent_at else "Erstellt"
        out.append(
            core_api.FlowDoc(
                kind=DELIVERY,
                id=d.id,
                label="Lieferschein" + (f" ({d.revision}. Fassung)" if d.revision > 1 else ""),
                path=f"/auftraege/{d.order_id}?tab=documents",
                number=number,
                day=d.created_at.astimezone().date(),
                status=status,
                tone="cancelled" if old else "good",
                void=old,
            )
        )
    return [d for d in out if d.id in ids]


async def up(session, refs) -> set:
    quotes = await session.scalars(
        select(Order.quote_id).where(Order.id.in_(refs.get(KIND, ())), Order.quote_id.is_not(None))
    )
    return {(QUOTE, i) for i in quotes}


async def down(session, refs) -> set:
    orders = await session.scalars(select(Order.id).where(Order.quote_id.in_(refs.get(QUOTE, ()))))
    notes = await session.scalars(
        select(OrderDocument.id).where(
            OrderDocument.order_id.in_(refs.get(KIND, ())), OrderDocument.kind == "delivery_note"
        )
    )
    return {(KIND, i) for i in orders} | {(DELIVERY, i) for i in notes}


# ---------- Nächster Schritt ----------


def order_action(flow) -> core_api.FlowAction | None:
    for q in flow.of(QUOTE):
        if q.state in ("open", "accepted"):
            return core_api.FlowAction("Auftrag anlegen", f"/auftraege/neu?angebot={q.id}")
    return None


def delivery_action(flow) -> core_api.FlowAction | None:
    for o in flow.of(KIND):
        if o.state in ("confirmed", "in_progress"):
            return core_api.FlowAction("Lieferschein erstellen", f"/auftraege/{o.id}?tab=documents")
    return None


# ---------- Offene Enden ----------


async def uninvoiced(session, scope: core_api.OpenEndScope):
    """Erledigte Aufträge ohne festgeschriebene Rechnung."""
    if not await core_api.module_active(session, "rechnungen"):
        return [], 0
    stmt = select(Order).where(Order.status == "done", Order.invoiced_at.is_(None))
    stmt = scope.filter(stmt, Order.id, Order.order_date)
    orders, total = await core_api.search_page(
        session, stmt.order_by(Order.order_date, Order.id), scope.limit
    )
    return await _docs(session, orders), total


async def rest_open(session, scope: core_api.OpenEndScope):
    """Laufende Aufträge, von denen erst ein Teil geliefert ist (seit 0.84)."""
    stmt = select(Order).where(Order.status.in_(OPEN), deliveries.partly_delivered())
    stmt = scope.filter(stmt, Order.id, Order.order_date)
    orders, total = await core_api.search_page(
        session, stmt.order_by(Order.order_date, Order.id), scope.limit
    )
    return await _docs(session, orders), total


async def quotes_without_order(session, scope: core_api.OpenEndScope):
    """Angenommene Angebote, zu denen es keinen (gültigen) Auftrag gibt."""
    quotes = await angebote.accepted_quotes(session, since=scope.since, ids=scope.ids)
    ordered = set(
        await session.scalars(
            select(Order.quote_id).where(
                Order.quote_id.in_([q.id for q in quotes]), Order.status != "cancelled"
            )
        )
    )
    missing = [q for q in quotes if q.id not in ordered and q.id not in scope.skip]
    names = await core_api.party_names(session, [q.party_id for q in missing[: scope.limit]])
    return [
        core_api.FlowDoc(
            kind=QUOTE,
            id=q.id,
            label="Angebot",
            path=f"/angebote/{q.id}",
            number=q.number,
            subtitle=" · ".join(x for x in (names.get(q.party_id), q.subject) if x),
            day=q.quote_date,
            amount=q.total_gross,
            status="Angenommen",
            tone="good",
        )
        for q in missing[: scope.limit]
    ], len(missing)


async def old_drafts(session, scope: core_api.OpenEndScope):
    """Auftragsentwürfe, die seit über einer Woche liegen (seit 0.78)."""
    created = func.date(Order.created_at)
    stmt = select(Order).where(
        Order.status == "draft",
        created < service.today() - timedelta(days=core_api.STALE_DAYS),
    )
    stmt = scope.filter(stmt, Order.id, created).order_by(Order.created_at, Order.id)
    rows, total = await core_api.search_page(session, stmt, scope.limit)
    return await _docs(session, rows), total
