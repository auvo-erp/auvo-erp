"""Suche in Angeboten: Bedingung für die Liste und Treffer der globalen Suche (seit 0.65)."""

from auvo_erp import core_api
from sqlalchemy import or_, select

from . import service
from .models import Quote

STATUS = {
    "draft": "Entwurf",
    "open": "Offen",
    "accepted": "Angenommen",
    "declined": "Abgelehnt",
    "replaced": "Ersetzt",
}


async def matches(session, q: str):
    """Nummer, Betreff, Kunde und durchsuchbare eigene Felder."""
    like = core_api.like_pattern(q)
    parties = [p.id for p in await core_api.search_parties(session, q, limit=200)]
    custom = [
        Quote.custom[k].astext.ilike(like)
        for k in await core_api.searchable_custom_fields(session, "angebote.quote")
    ]
    return or_(
        Quote.number.ilike(like), Quote.subject.ilike(like), Quote.party_id.in_(parties), *custom
    )


async def search(session, q: str, limit: int):
    quotes, total = await core_api.search_page(
        session,
        select(Quote)
        .where(Quote.status != "replaced", await matches(session, q))
        .order_by(core_api.exact_first(q, Quote.number), Quote.quote_date.desc(), Quote.id),
        limit,
    )
    names = await core_api.party_names(session, [x.party_id for x in quotes])
    return [
        core_api.SearchHit(
            id=x.id,
            title=names.get(x.party_id, ""),
            path=f"/angebote/{x.id}",
            number=x.number,
            subtitle=x.subject,
            day=x.quote_date,
            amount=x.total_gross,
            status="Abgelaufen" if service.expired(x) else STATUS[x.status],
        )
        for x in quotes
    ], total
