"""Suche in Artikeln und Dienstleistungen: Bedingung für die Liste und Treffer der globalen
Suche (seit 0.65)."""

from auvo_erp import core_api
from sqlalchemy import or_, select

from .models import Item


async def matches(session, q: str):
    """Nummer, Bezeichnung, EAN, Variante und durchsuchbare eigene Felder."""
    like = core_api.like_pattern(q)
    custom = [
        Item.custom[k].astext.ilike(like)
        for k in await core_api.searchable_custom_fields(session, "artikel.item")
    ]
    return or_(
        Item.number.ilike(like),
        Item.name.ilike(like),
        Item.ean.ilike(like),
        Item.variant_label.ilike(like),
        *custom,
    )


def with_variants(match):
    """Grundartikel auch finden, wenn nur eine Variante passt (Nummer, EAN)."""
    return or_(match, Item.id.in_(select(Item.parent_id).where(Item.parent_id.is_not(None), match)))


def _search(kind: str, path: str):
    async def search(session, q: str, limit: int):
        exact = core_api.exact_first(q, Item.number, Item.ean)
        items, total = await core_api.search_page(
            session,
            select(Item)
            .where(
                Item.archived_at.is_(None),
                Item.parent_id.is_(None),
                Item.kind == kind,
                with_variants(await matches(session, q)),
            )
            .order_by(exact, Item.name, Item.id),
            limit,
        )
        # genau eingegebene Nummer oder EAN einer Variante: deren Seite, vor den übrigen
        variants = await session.scalars(
            select(Item)
            .where(
                Item.archived_at.is_(None),
                Item.parent_id.is_not(None),
                Item.kind == kind,
                exact == 0,
            )
            .limit(limit)
        )
        hits = [
            core_api.SearchHit(
                id=x.id,
                title=x.name,
                path=f"{path}/{x.id}",
                number=x.number,
                subtitle=x.variant_label,
                amount=x.price_gross,
                keys=(x.ean,),
            )
            for x in [*variants, *items]
        ]
        return hits[:limit], total

    return search


search_products = _search("product", "/artikel")
search_services = _search("service", "/artikel/leistungen")
