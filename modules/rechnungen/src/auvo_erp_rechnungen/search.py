"""Suche in Rechnungen und Mahnungen: Bedingungen für die Listen und Treffer der globalen Suche
(seit 0.65)."""

from auvo_erp import core_api
from sqlalchemy import func, or_, select

from .models import Dunning, Invoice

STATUS = {
    "draft": "Entwurf",
    "open": "Offen",
    "partial": "Teilweise bezahlt",
    "paid": "Bezahlt",
    "cancelled": "Storniert",
}
KIND = {
    "invoice": None,
    "advance": "Abschlagsrechnung",
    "final": "Schlussrechnung",
    "cancellation": "Stornorechnung",
    "credit_note": "Rechnungskorrektur",
}
DUNNING_STATUS = {"draft": "Entwurf", "issued": "Ausgestellt", "cancelled": "Storniert"}


async def matches(session, q: str):
    """Nummer, Betreff, Bestellnummer, Auftragsnummer, Kunde, durchsuchbare eigene Felder und
    der genaue Betrag (brutto oder zu zahlen, ohne Vorzeichen)."""
    like = core_api.like_pattern(q)
    parties = [p.id for p in await core_api.search_parties(session, q, limit=200)]
    more = [
        Invoice.custom[k].astext.ilike(like)
        for k in await core_api.searchable_custom_fields(session, "rechnungen.invoice")
    ]
    amount = core_api.search_amount(q)
    if amount:
        more += [func.abs(Invoice.total_gross) == amount, func.abs(Invoice.amount_due) == amount]
    return or_(
        Invoice.number.ilike(like),
        Invoice.subject.ilike(like),
        Invoice.customer_reference.ilike(like),
        Invoice.order_number.ilike(like),
        Invoice.party_id.in_(parties),
        *more,
    )


async def search(session, q: str, limit: int):
    invoices, total = await core_api.search_page(
        session,
        select(Invoice)
        .where(await matches(session, q))
        .order_by(
            core_api.exact_first(q, Invoice.number, Invoice.customer_reference),
            Invoice.invoice_date.desc(),
            Invoice.number.desc().nulls_first(),
            Invoice.id,
        ),
        limit,
    )
    names = await core_api.party_names(session, [x.party_id for x in invoices])
    return [
        core_api.SearchHit(
            id=x.id,
            title=names.get(x.party_id, ""),
            path=f"/rechnungen/{x.id}",
            number=x.number,
            subtitle=" · ".join(t for t in (KIND[x.kind], x.subject) if t) or None,
            day=x.invoice_date,
            amount=x.total_gross,
            status=STATUS[x.status],
            keys=(x.customer_reference,),
        )
        for x in invoices
    ], total


async def dunning_matches(session, q: str):
    """Nummer der Mahnung oder Kunde."""
    parties = [p.id for p in await core_api.search_parties(session, q, limit=200)]
    return or_(Dunning.number.ilike(core_api.like_pattern(q)), Dunning.party_id.in_(parties))


async def search_dunnings(session, q: str, limit: int):
    dunnings, total = await core_api.search_page(
        session,
        select(Dunning)
        .where(await dunning_matches(session, q))
        .order_by(core_api.exact_first(q, Dunning.number), Dunning.dunning_date.desc(), Dunning.id),
        limit,
    )
    names = await core_api.party_names(session, [x.party_id for x in dunnings])
    return [
        core_api.SearchHit(
            id=x.id,
            title=names.get(x.party_id, ""),
            path=f"/rechnungen/mahnungen/{x.id}",
            number=x.number,
            subtitle=x.level_name,
            day=x.dunning_date,
            amount=x.total,
            status=DUNNING_STATUS[x.status],
        )
        for x in dunnings
    ], total
