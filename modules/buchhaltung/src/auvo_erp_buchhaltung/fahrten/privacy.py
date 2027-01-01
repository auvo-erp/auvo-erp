"""Auskunft und Löschung: Fahrten zu einem Kunden (seit 0.70)."""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import delete, select

from .models import Trip


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    trips = await session.scalars(select(Trip).where(Trip.party_id == party_id).order_by(Trip.day))
    return [
        core_api.PrivacyItem(
            t.id,
            "Fahrt",
            t.day,
            "document",  # Nachweis der Fahrtkosten
            {"Ziel": t.destination, "Zweck": t.purpose},
            entity_type="buchhaltung.trip",
        )
        for t in trips
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    await session.execute(delete(Trip).where(Trip.id.in_([i.id for i in items])))
