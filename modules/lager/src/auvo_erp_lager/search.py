"""Suche in Wareneingängen: Bedingung für die Liste und Treffer der globalen Suche (seit 0.65)."""

from auvo_erp import core_api
from sqlalchemy import or_, select

from .models import LagerReceipt

STATUS = {"draft": "Entwurf", "booked": "Gebucht", "cancelled": "Storniert"}


async def matches(session, q: str):
    """Nummer, Lieferschein, Eingangsrechnung oder Lieferant."""
    like = core_api.like_pattern(q)
    parties = [p.id for p in await core_api.search_parties(session, q, limit=200)]
    return or_(
        LagerReceipt.number.ilike(like),
        LagerReceipt.delivery_note.ilike(like),
        LagerReceipt.invoice_number.ilike(like),
        LagerReceipt.party_id.in_(parties),
    )


async def search(session, q: str, limit: int):
    receipts, total = await core_api.search_page(
        session,
        select(LagerReceipt)
        .where(await matches(session, q))
        .order_by(
            core_api.exact_first(q, LagerReceipt.number, LagerReceipt.delivery_note),
            LagerReceipt.receipt_date.desc(),
            LagerReceipt.id,
        ),
        limit,
    )
    names = await core_api.party_names(session, [x.party_id for x in receipts])
    return [
        core_api.SearchHit(
            id=x.id,
            title=names.get(x.party_id) or "Ohne Lieferant",
            path=f"/lager/wareneingang/{x.id}",
            number=x.number,
            subtitle=f"Lieferschein {x.delivery_note}" if x.delivery_note else None,
            day=x.receipt_date,
            status=STATUS[x.status],
            keys=(x.delivery_note,),
        )
        for x in receipts
    ], total
