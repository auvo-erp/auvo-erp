"""Rechnungen, Mahnungen und Zahlungen im Belegfluss, offene Enden (seit 0.75)."""

from datetime import timedelta

from auvo_erp import core_api
from sqlalchemy import func, or_, select

from . import service
from .models import Deduction, Dunning, DunningItem, Invoice, Payment
from .search import DUNNING_STATUS, STATUS

KIND = "rechnungen.invoice"
PAYMENT = "rechnungen.payment"
DUNNING = "rechnungen.dunning"
ORDER = "auftraege.order"
TONE = {"open": "info", "partial": "info", "paid": "good", "cancelled": "cancelled"}


async def _docs(session, invoices) -> list[core_api.FlowDoc]:
    names = await core_api.party_names(session, [x.party_id for x in invoices])
    out = []
    for x in invoices:
        billed = x.kind in service.CORRECTABLE  # nicht Storno und Rechnungskorrektur
        overdue = billed and service.is_overdue(x)
        out.append(
            core_api.FlowDoc(
                kind=KIND,
                id=x.id,
                label=service.title(x),
                path=f"/rechnungen/{x.id}",
                number=x.number,
                subtitle=" · ".join(t for t in (names.get(x.party_id), x.subject) if t),
                day=x.invoice_date,
                amount=x.total_gross,
                status="Überfällig" if overdue else STATUS[x.status],
                tone="warn" if overdue else TONE.get(x.status, "neutral"),
                step_state=None
                if x.status in ("draft", "cancelled")
                else ("Gesendet" if x.sent_at else "Erstellt"),
                state=x.status,
                void=not billed or x.status == "cancelled",
                open=max(x.amount_due - x.paid_amount, 0)
                if billed and x.status in ("open", "partial", "paid")
                else None,
                due=x.due_date,
            )
        )
    return out


async def load(session, ids) -> list[core_api.FlowDoc]:
    rows = await session.scalars(select(Invoice).where(Invoice.id.in_(ids)))
    return await _docs(session, list(rows))


async def load_payments(session, ids) -> list[core_api.FlowDoc]:
    rows = await session.execute(
        select(Payment, Invoice.number)
        .join(Invoice, Invoice.id == Payment.invoice_id)
        .where(Payment.id.in_(ids))
    )
    return [
        core_api.FlowDoc(
            kind=PAYMENT,
            id=p.id,
            label="Zahlung",
            path=f"/rechnungen/{p.invoice_id}?tab=payments",
            subtitle=" · ".join(t for t in (f"zu {number}" if number else None, p.note) if t),
            day=p.paid_on,
            amount=p.amount,
            status=service.METHODS[p.method],
        )
        for p, number in rows
    ]


async def load_dunnings(session, ids) -> list[core_api.FlowDoc]:
    rows = await session.scalars(select(Dunning).where(Dunning.id.in_(ids)))
    return [
        core_api.FlowDoc(
            kind=DUNNING,
            id=d.id,
            label=d.level_name,
            path=f"/rechnungen/mahnungen/{d.id}",
            number=d.number,
            day=d.dunning_date,
            amount=d.total,
            status=DUNNING_STATUS[d.status],
            tone={"issued": "warn", "cancelled": "cancelled"}.get(d.status, "neutral"),
            void=d.status == "cancelled",
        )
        for d in rows
    ]


async def up(session, refs) -> set:
    ids = refs.get(KIND, ())
    rows = await session.execute(
        select(Invoice.order_id, Invoice.cancels_id).where(Invoice.id.in_(ids))
    )
    found = set()
    for order_id, cancels_id in rows:
        found |= {(ORDER, order_id), (KIND, cancels_id)}
    advances = await session.scalars(
        select(Deduction.advance_id).where(Deduction.invoice_id.in_(ids))
    )
    found |= {(KIND, i) for i in advances}
    return {r for r in found if r[1] is not None}


async def down(session, refs) -> set:
    ids = refs.get(KIND, ())
    finals = select(Deduction.invoice_id).where(Deduction.advance_id.in_(ids))
    invoices = await session.scalars(
        select(Invoice.id).where(
            or_(
                Invoice.order_id.in_(refs.get(ORDER, ())),
                Invoice.cancels_id.in_(ids),
                Invoice.id.in_(finals),
            )
        )
    )
    payments = await session.scalars(select(Payment.id).where(Payment.invoice_id.in_(ids)))
    dunnings = await session.scalars(
        select(DunningItem.dunning_id).where(DunningItem.invoice_id.in_(ids))
    )
    return (
        {(KIND, i) for i in invoices}
        | {(PAYMENT, i) for i in payments}
        | {(DUNNING, i) for i in dunnings}
    )


def invoice_action(flow) -> core_api.FlowAction | None:
    for o in flow.of(ORDER):
        if o.state in ("confirmed", "in_progress", "done"):
            return core_api.FlowAction("Rechnung erstellen", f"/rechnungen/neu?auftrag={o.id}")
    return None


async def old_drafts(session, scope: core_api.OpenEndScope):
    """Rechnungsentwürfe, die seit über einer Woche liegen."""
    created = func.date(Invoice.created_at)
    stmt = select(Invoice).where(
        Invoice.status == "draft", created < service.today() - timedelta(days=core_api.STALE_DAYS)
    )
    stmt = scope.filter(stmt, Invoice.id, created)
    invoices, total = await core_api.search_page(
        session, stmt.order_by(Invoice.created_at, Invoice.id), scope.limit
    )
    return await _docs(session, invoices), total
