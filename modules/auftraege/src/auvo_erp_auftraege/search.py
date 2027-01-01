"""Suche in Aufträgen: Bedingung für die Liste und Treffer der globalen Suche (seit 0.65)."""

from auvo_erp import core_api
from sqlalchemy import or_, select

from .models import Order, OrderDocument, Shipment

STATUS = {
    "draft": "Entwurf",
    "confirmed": "Bestätigt",
    "in_progress": "In Arbeit",
    "done": "Erledigt",
    "cancelled": "Storniert",
}


async def matches(session, q: str):
    """Nummer (auch die eines Lieferscheins), Sendungsnummer, Betreff, Bestellnummer,
    Angebotsnummer, Kunde und durchsuchbare eigene Felder."""
    like = core_api.like_pattern(q)
    parties = [p.id for p in await core_api.search_parties(session, q, limit=200)]
    custom = [
        Order.custom[k].astext.ilike(like)
        for k in await core_api.searchable_custom_fields(session, "auftraege.order")
    ]
    return or_(
        Order.number.ilike(like),
        Order.id.in_(select(OrderDocument.order_id).where(OrderDocument.number.ilike(like))),
        Order.id.in_(
            select(Shipment.order_id).where(
                Shipment.tracking_number.ilike(core_api.like_pattern("".join(q.split())))
            )
        ),
        Order.subject.ilike(like),
        Order.customer_reference.ilike(like),
        Order.quote_number.ilike(like),
        Order.party_id.in_(parties),
        *custom,
    )


async def search(session, q: str, limit: int):
    orders, total = await core_api.search_page(
        session,
        select(Order)
        .where(await matches(session, q))
        .order_by(
            core_api.exact_first(q, Order.number, Order.customer_reference),
            Order.order_date.desc(),
            Order.id,
        ),
        limit,
    )
    names = await core_api.party_names(session, [x.party_id for x in orders])
    return [
        core_api.SearchHit(
            id=x.id,
            title=names.get(x.party_id, ""),
            path=f"/auftraege/{x.id}",
            number=x.number,
            subtitle=x.subject or x.customer_reference,
            day=x.order_date,
            amount=x.total_gross,
            status=STATUS[x.status],
            keys=(x.customer_reference,),
        )
        for x in orders
    ], total
