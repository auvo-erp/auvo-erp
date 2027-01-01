"""Suche in Produktionsaufträgen: Bedingung für die Liste und Treffer der globalen Suche
(seit 0.65)."""

from auvo_erp import core_api
from sqlalchemy import or_, select

from .models import ProductionOrder

STATUS = {"planned": "Geplant", "running": "Läuft", "done": "Fertig", "cancelled": "Storniert"}


def matches(q: str):
    """Nummer des Auftrags, Nummer oder Bezeichnung des Endprodukts."""
    like = core_api.like_pattern(q)
    return or_(
        ProductionOrder.number.ilike(like),
        ProductionOrder.product_number.ilike(like),
        ProductionOrder.product_name.ilike(like),
    )


async def search(session, q: str, limit: int):
    orders, total = await core_api.search_page(
        session,
        select(ProductionOrder)
        .where(matches(q))
        .order_by(
            core_api.exact_first(q, ProductionOrder.number),
            ProductionOrder.created_at.desc(),
            ProductionOrder.id,
        ),
        limit,
    )
    return [
        core_api.SearchHit(
            id=x.id,
            title=x.product_name,
            path=f"/produktion/{x.id}",
            number=x.number,
            day=x.due_date or x.start_date,
            status=STATUS[x.status],
        )
        for x in orders
    ], total
