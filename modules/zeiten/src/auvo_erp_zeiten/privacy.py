"""Auskunft und Löschung: Zeiten zu einem Kunden.

Beim Löschen verschwinden Kunde, Auftrag und Notiz; Tag, Dauer und Tätigkeit bleiben ohne Bezug
stehen, damit die Auswertung stimmt.
"""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import select, update

from .models import ENTITY, Activity, TimeEntry
from .service import duration


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    rows = await session.execute(
        select(TimeEntry, Activity.name)
        .join(Activity, Activity.id == TimeEntry.activity_id)
        .where(TimeEntry.party_id == party_id)
        .order_by(TimeEntry.day, TimeEntry.created_at)
    )
    return [
        core_api.PrivacyItem(
            e.id,
            f"{name}, {duration(e.minutes)}" if e.minutes else f"{name}, Uhr läuft",
            e.day,
            fields={"Notiz": e.note},
            entity_type=ENTITY,
        )
        for e, name in rows.all()
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    await session.execute(
        update(TimeEntry)
        .where(TimeEntry.id.in_([i.id for i in items]))
        .values(party_id=None, order_id=None, note=None)
    )
