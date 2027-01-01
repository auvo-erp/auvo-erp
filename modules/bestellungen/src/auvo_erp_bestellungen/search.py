"""Suche in Bestellungen: Bedingung für die Liste und Treffer der globalen Suche."""

from auvo_erp import core_api
from sqlalchemy import or_, select

from .models import PurchaseOrder, PurchaseOrderLine

STATUS = {
    "draft": "Entwurf",
    "ordered": "Bestellt",
    "partial": "Teilweise geliefert",
    "received": "Geliefert",
    "cancelled": "Storniert",
}


async def matches(session, q: str):
    """Nummer, Nummer beim Lieferanten, Lieferant, Artikel und Auftrag der Positionen."""
    like = core_api.like_pattern(q)
    parties = [p.id for p in await core_api.search_parties(session, q, limit=200)]
    lines = select(PurchaseOrderLine.order_id).where(
        or_(
            PurchaseOrderLine.name.ilike(like),
            PurchaseOrderLine.item_number.ilike(like),
            PurchaseOrderLine.supplier_number.ilike(like),
            PurchaseOrderLine.sales_order_number.ilike(like),
        )
    )
    return or_(
        PurchaseOrder.number.ilike(like),
        PurchaseOrder.supplier_reference.ilike(like),
        PurchaseOrder.party_id.in_(parties),
        PurchaseOrder.id.in_(lines),
    )


async def search(session, q: str, limit: int):
    orders, total = await core_api.search_page(
        session,
        select(PurchaseOrder)
        .where(await matches(session, q))
        .order_by(
            core_api.exact_first(q, PurchaseOrder.number, PurchaseOrder.supplier_reference),
            PurchaseOrder.order_date.desc(),
            PurchaseOrder.id,
        ),
        limit,
    )
    names = await core_api.party_names(session, [x.party_id for x in orders])
    return [
        core_api.SearchHit(
            id=x.id,
            title=names.get(x.party_id, ""),
            path=f"/bestellungen/{x.id}",
            number=x.number,
            subtitle=x.supplier_reference,
            day=x.order_date,
            amount=x.total_net,
            status=STATUS[x.status],
            keys=(x.supplier_reference,),
        )
        for x in orders
    ], total
