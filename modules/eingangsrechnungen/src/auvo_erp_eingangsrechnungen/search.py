"""Suche in Eingangsrechnungen: Bedingung für die Liste und Treffer der globalen Suche
(seit 0.65)."""

from auvo_erp import core_api
from sqlalchemy import func, or_, select

from .models import PurchaseInvoice

STATUS = {
    "draft": "Entwurf",
    "open": "Offen",
    "partial": "Teilweise bezahlt",
    "paid": "Bezahlt",
    "cancelled": "Storniert",
}


async def matches(session, q: str):
    """Eigene Nummer, Nummer des Lieferanten, Lieferant, Verwendungszweck und der genaue
    Bruttobetrag (ohne Vorzeichen)."""
    like = core_api.like_pattern(q)
    parties = [p.id for p in await core_api.search_parties(session, q, role="supplier", limit=200)]
    amount = core_api.search_amount(q)
    return or_(
        PurchaseInvoice.number.ilike(like),
        PurchaseInvoice.supplier_number.ilike(like),
        PurchaseInvoice.supplier_name.ilike(like),
        PurchaseInvoice.payment_reference.ilike(like),
        PurchaseInvoice.party_id.in_(parties),
        *([func.abs(PurchaseInvoice.total_gross) == amount] if amount else []),
    )


async def search(session, q: str, limit: int):
    invoices, total = await core_api.search_page(
        session,
        select(PurchaseInvoice)
        .where(await matches(session, q))
        .order_by(
            core_api.exact_first(q, PurchaseInvoice.number, PurchaseInvoice.supplier_number),
            PurchaseInvoice.invoice_date.desc().nulls_first(),
            PurchaseInvoice.id,
        ),
        limit,
    )
    names = await core_api.party_names(session, [x.party_id for x in invoices])
    return [
        core_api.SearchHit(
            id=x.id,
            title=names.get(x.party_id) or x.supplier_name or "Ohne Lieferant",
            path=f"/eingangsrechnungen/{x.id}",
            number=x.number,
            subtitle=" · ".join(
                t for t in ("Gutschrift" if x.kind == "credit_note" else "", x.supplier_number) if t
            )
            or None,
            day=x.invoice_date,
            amount=x.total_gross,
            status=STATUS[x.status],
            keys=(x.supplier_number,),
        )
        for x in invoices
    ], total
