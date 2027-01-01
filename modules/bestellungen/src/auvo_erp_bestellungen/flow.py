"""Bestellungen im Belegfluss, offene Enden (seit 0.75)."""

from datetime import timedelta

from auvo_erp import core_api
from sqlalchemy import func, select

from . import invoices, service, stock
from .models import InvoiceLink, PurchaseOrder, PurchaseOrderLine
from .search import STATUS

KIND = "bestellungen.order"
SALES = "auftraege.order"
INVOICE = "eingangsrechnungen.invoice"
TONE = {"ordered": "info", "partial": "info", "received": "good", "cancelled": "cancelled"}


async def _docs(session, orders) -> list[core_api.FlowDoc]:
    names = await core_api.party_names(session, [o.party_id for o in orders])
    out = []
    for o in orders:
        late = o.status in service.OPEN and o.expected_date and o.expected_date < service.today()
        shared = len({ln.sales_order_id for ln in o.lines if ln.sales_order_id}) > 1
        out.append(
            core_api.FlowDoc(
                kind=KIND,
                id=o.id,
                label="Bestellung",
                path=f"/bestellungen/{o.id}",
                number=o.number,
                subtitle=" · ".join(t for t in (names.get(o.party_id), o.supplier_reference) if t),
                day=o.order_date,
                amount=o.total_net,
                net=True,
                status="Lieferung überfällig" if late else STATUS[o.status],
                tone="warn" if late else TONE.get(o.status, "neutral"),
                hint="für mehrere Aufträge" if shared else None,
                state=o.status,
                void=o.status == "cancelled",
            )
        )
    return out


async def load(session, ids) -> list[core_api.FlowDoc]:
    rows = await session.scalars(select(PurchaseOrder).where(PurchaseOrder.id.in_(ids)))
    return await _docs(session, list(rows))


async def up(session, refs) -> set:
    sales = await session.scalars(
        select(PurchaseOrderLine.sales_order_id).where(
            PurchaseOrderLine.order_id.in_(refs.get(KIND, ())),
            PurchaseOrderLine.sales_order_id.is_not(None),
        )
    )
    orders = await session.scalars(
        select(InvoiceLink.order_id).where(InvoiceLink.invoice_id.in_(refs.get(INVOICE, ())))
    )
    return {(SALES, i) for i in sales} | {(KIND, i) for i in orders}


async def down(session, refs) -> set:
    orders = await session.scalars(
        select(PurchaseOrderLine.order_id).where(
            PurchaseOrderLine.sales_order_id.in_(refs.get(SALES, ()))
        )
    )
    bills = await session.scalars(
        select(InvoiceLink.invoice_id).where(InvoiceLink.order_id.in_(refs.get(KIND, ())))
    )
    return {(KIND, i) for i in orders} | {(INVOICE, i) for i in bills}


async def without_invoice(session, scope: core_api.OpenEndScope):
    """Gelieferte Bestellungen, zu denen keine gültige Eingangsrechnung gehört, weder direkt noch
    über einen Wareneingang."""
    ei = await invoices.api(session)
    if ei is None:
        return [], 0
    delivered = select(PurchaseOrderLine.order_id).where(
        PurchaseOrderLine.received_stock + PurchaseOrderLine.received_manual > 0
    )
    stmt = select(PurchaseOrder).where(
        PurchaseOrder.status == "received", PurchaseOrder.id.in_(delivered)
    )
    stmt = scope.filter(stmt, PurchaseOrder.id, PurchaseOrder.order_date)
    orders = list(await session.scalars(stmt.order_by(PurchaseOrder.order_date, PurchaseOrder.id)))
    ids = [o.id for o in orders]
    links = {
        (order_id, invoice_id)
        for order_id, invoice_id in await session.execute(
            select(InvoiceLink.order_id, InvoiceLink.invoice_id).where(
                InvoiceLink.order_id.in_(ids)
            )
        )
    }
    if (lager := await stock.api(session)) is not None:
        links |= await lager.invoices_of_orders(session, ids)
    valid = await ei.valid_invoices(session, {i for _o, i in links})
    billed = {o for o, i in links if i in valid}
    missing = [o for o in orders if o.id not in billed and o.id not in scope.skip]
    return await _docs(session, missing[: scope.limit]), len(missing)


async def old_drafts(session, scope: core_api.OpenEndScope):
    """Bestellentwürfe, die seit über einer Woche liegen (seit 0.78)."""
    created = func.date(PurchaseOrder.created_at)
    stmt = select(PurchaseOrder).where(
        PurchaseOrder.status == "draft",
        created < service.today() - timedelta(days=core_api.STALE_DAYS),
    )
    stmt = scope.filter(stmt, PurchaseOrder.id, created).order_by(
        PurchaseOrder.created_at, PurchaseOrder.id
    )
    rows, total = await core_api.search_page(session, stmt, scope.limit)
    return await _docs(session, rows), total
