"""Suche im Kundenstamm: Bedingung für die Liste (`GET /api/parties?q=`) und die globale Suche."""

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..fields.models import FieldDefinition
from ..search import (
    SearchDef,
    SearchHit,
    exact_first,
    like_pattern,
    register_search,
    search_page,
    search_phone,
)
from .models import Address, Contact, Party


def not_pure_supplier():
    """Kundenliste: Kunden, Interessenten und Partner ohne Rolle."""
    return or_(
        Party.is_supplier.is_(False), Party.is_customer.is_(True), Party.is_prospect.is_(True)
    )


async def party_matches(session: AsyncSession, q: str):
    """Name, Nummer, E-Mail, USt-IdNr., Telefon, Ort, Ansprechpartner und eigene Felder, die als
    durchsuchbar markiert sind."""
    like = like_pattern(q)
    searchable = (
        await session.execute(
            select(FieldDefinition.entity, FieldDefinition.key).where(
                FieldDefinition.searchable.is_(True),
                FieldDefinition.archived_at.is_(None),
                FieldDefinition.entity.in_(("party", "contact")),
            )
        )
    ).all()
    party = [Party.custom[k].astext.ilike(like) for e, k in searchable if e == "party"]
    contact = [Contact.custom[k].astext.ilike(like) for e, k in searchable if e == "contact"]
    if digits := search_phone(q):

        def has_digits(column):
            return func.regexp_replace(column, r"\D", "", "g").contains(digits)

        party.append(has_digits(Party.phone))
        contact += [has_digits(Contact.phone), has_digits(Contact.mobile)]
    return or_(
        Party.display_name.ilike(like),
        Party.number.ilike(like),
        Party.email.ilike(like),
        Party.vat_id.ilike(like),
        *party,
        exists().where(
            Address.party_id == Party.id,
            or_(Address.city.ilike(like), Address.postal_code.ilike(like)),
        ),
        exists().where(
            Contact.party_id == Party.id,
            or_(
                func.concat_ws(" ", Contact.first_name, Contact.last_name).ilike(like),
                Contact.email.ilike(like),
                *contact,
            ),
        ),
    )


def _search(condition):
    async def search(session: AsyncSession, q: str, limit: int) -> tuple[list[SearchHit], int]:
        starts = Party.display_name.ilike(like_pattern(q)[1:])
        parties, total = await search_page(
            session,
            select(Party)
            .where(Party.archived_at.is_(None), condition(), await party_matches(session, q))
            .order_by(exact_first(q, Party.number), starts.desc(), Party.display_name, Party.id),
            limit,
        )
        cities = dict(
            (
                await session.execute(
                    select(Address.party_id, Address.city)
                    .where(Address.party_id.in_([p.id for p in parties]))
                    # der letzte Eintrag je Partner gewinnt: Standard-Rechnungsadresse
                    .order_by((Address.kind == "billing"), Address.is_default)
                )
            ).all()
        )
        return [
            SearchHit(
                id=p.id,
                title=p.display_name,
                path=f"/kunden/{p.id}",
                number=p.number,
                subtitle=cities.get(p.id),
            )
            for p in parties
        ], total

    return search


register_search(
    SearchDef(
        "core.customers",
        None,
        "Kunden",
        "parties.read",
        _search(not_pure_supplier),
        "/kunden",
        order=10,
    )
)
register_search(
    SearchDef(
        "core.suppliers",
        None,
        "Lieferanten",
        "parties.read",
        _search(lambda: Party.is_supplier.is_(True)),
        "/lieferanten",
        order=20,
    )
)
