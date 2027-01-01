"""Auskunft und Löschung: Kundenkonto und Bestellungen im Shop (seit 0.70).

Die Zuordnung zum Kundenkonto geht immer mit, auch bei einer Sperre: Bestellt der Kunde wieder,
entsteht ein neuer Kunde. Im Shop selbst löscht das Modul nichts.
"""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from auvo_erp_auftraege import public as auftraege
from sqlalchemy import delete, func, or_, select, update

from .models import ShopCustomer, ShopOrder


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    customers = list(
        await session.scalars(select(ShopCustomer).where(ShopCustomer.party_id == party_id))
    )
    items = [
        core_api.PrivacyItem(c.id, "Kundenkonto im Shop", fields={"Kennung im Shop": c.external_id})
        for c in customers
    ]
    orders = await auftraege.orders_for_party(session, party_id, include_cancelled=True)
    party = await core_api.get_party(session, party_id)
    emails = (
        [e.lower() for e in {party.email, *(c.email for c in party.contacts)} if e] if party else []
    )
    rows = await session.scalars(
        select(ShopOrder)
        .where(
            or_(
                ShopOrder.order_id.in_([o.id for o in orders]),
                # wartet auf Klärung und ist noch keinem Kunden zugeordnet
                func.lower(ShopOrder.data["email"].astext).in_(emails),
            )
        )
        .order_by(ShopOrder.ordered_at)
    )
    return items + [
        core_api.PrivacyItem(
            r.id,
            f"Bestellung {r.number or r.external_id} im Shop",
            r.ordered_at.astimezone().date() if r.ordered_at else None,
            fields={
                "Name": r.customer_name,
                "Betrag": f"{core_api.format_money(r.total_gross)} €"
                if r.total_gross is not None
                else None,
            },
        )
        for r in rows
        if r.customer_name or r.data
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    """Bestellungen behalten nur Nummer und Betrag, damit der Abgleich sie nicht neu holt."""
    ids = [i.id for i in items]
    await session.execute(delete(ShopCustomer).where(ShopCustomer.id.in_(ids)))
    await session.execute(
        update(ShopOrder)
        .where(ShopOrder.id.in_(ids), ShopOrder.state == "review")
        .values(state="skipped", message="Gelöscht (Datenschutz)")
    )
    await session.execute(
        update(ShopOrder).where(ShopOrder.id.in_(ids)).values(customer_name=None, data=None)
    )
