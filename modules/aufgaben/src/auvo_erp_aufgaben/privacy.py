"""Auskunft und Löschung: Aufgaben zu einem Kunden (seit 0.70)."""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import delete, select

from .models import ENTITY, Task


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    tasks = await session.scalars(
        select(Task).where(Task.party_id == party_id).order_by(Task.created_at)
    )
    return [
        core_api.PrivacyItem(
            t.id,
            f"Aufgabe „{t.title}“",
            t.due or t.created_at.astimezone().date(),
            fields={
                "Notiz": t.note,
                "Bezug": t.ref_label,
                "Stand": "erledigt" if t.done_at else "offen",
            },
            entity_type=ENTITY,
        )
        for t in tasks
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    await session.execute(delete(Task).where(Task.id.in_([i.id for i in items])))
