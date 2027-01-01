"""Wareneingänge im Belegfluss, offene Enden (seit 0.75)."""

from auvo_erp import core_api
from sqlalchemy import select

from .models import LagerReceipt
from .search import STATUS

KIND = "lager.receipt"
PURCHASE = "bestellungen.order"
INVOICE = "eingangsrechnungen.invoice"
TONE = {"booked": "good", "cancelled": "cancelled"}


async def _docs(session, rows) -> list[core_api.FlowDoc]:
    names = await core_api.party_names(session, [r.party_id for r in rows])
    return [
        core_api.FlowDoc(
            kind=KIND,
            id=r.id,
            label="Wareneingang",
            path=f"/lager/wareneingang/{r.id}",
            number=r.number,
            subtitle=" · ".join(
                t
                for t in (
                    names.get(r.party_id) if r.party_id else None,
                    r.delivery_note and f"Lieferschein {r.delivery_note}",
                )
                if t
            ),
            day=r.receipt_date,
            status=STATUS[r.status],
            tone=TONE.get(r.status, "neutral"),
            state=r.status,
            void=r.status == "cancelled",
        )
        for r in rows
    ]


async def load(session, ids) -> list[core_api.FlowDoc]:
    rows = await session.scalars(select(LagerReceipt).where(LagerReceipt.id.in_(ids)))
    return await _docs(session, list(rows))


async def up(session, refs) -> set:
    orders = await session.scalars(
        select(LagerReceipt.purchase_order_id).where(
            LagerReceipt.id.in_(refs.get(KIND, ())), LagerReceipt.purchase_order_id.is_not(None)
        )
    )
    receipts = await session.scalars(
        select(LagerReceipt.id).where(LagerReceipt.invoice_id.in_(refs.get(INVOICE, ())))
    )
    return {(PURCHASE, i) for i in orders} | {(KIND, i) for i in receipts}


async def down(session, refs) -> set:
    receipts = await session.scalars(
        select(LagerReceipt.id).where(LagerReceipt.purchase_order_id.in_(refs.get(PURCHASE, ())))
    )
    invoices = await session.scalars(
        select(LagerReceipt.invoice_id).where(
            LagerReceipt.id.in_(refs.get(KIND, ())), LagerReceipt.invoice_id.is_not(None)
        )
    )
    return {(KIND, i) for i in receipts} | {(INVOICE, i) for i in invoices}


def expected(flow) -> bool:
    """Fehlenden Wareneingang nur zeigen, solange Ware aussteht: Lieferungen lassen sich an der
    Bestellung auch von Hand erfassen."""
    return any(o.state != "received" for o in flow.of(PURCHASE))


async def without_invoice(session, scope: core_api.OpenEndScope):
    """Gebuchte Wareneingänge eines Lieferanten ohne Rechnung. Gehören sie zu einer Bestellung,
    prüft das Modul Bestellungen."""
    if not await core_api.module_active(session, "eingangsrechnungen"):
        return [], 0
    stmt = select(LagerReceipt).where(
        LagerReceipt.status == "booked",
        LagerReceipt.party_id.is_not(None),
        LagerReceipt.purchase_order_id.is_(None),
        LagerReceipt.invoice_id.is_(None),
    )
    stmt = scope.filter(stmt, LagerReceipt.id, LagerReceipt.receipt_date)
    rows, total = await core_api.search_page(
        session, stmt.order_by(LagerReceipt.receipt_date, LagerReceipt.id), scope.limit
    )
    return await _docs(session, rows), total
