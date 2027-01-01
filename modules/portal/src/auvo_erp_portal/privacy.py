"""Auskunft und Löschung: an einen Kunden verschickte Links."""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import delete, select

from .models import PortalLink


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    rows = await session.scalars(
        select(PortalLink).where(PortalLink.party_id == party_id).order_by(PortalLink.created_at)
    )
    return [
        core_api.PrivacyItem(
            x.id,
            "Link ins Kundenportal",
            x.created_at.astimezone().date(),
            fields={
                "Gesendet an": x.sent_to,
                "Zuerst geöffnet": x.first_opened_at,
                "Zuletzt geöffnet": x.last_opened_at,
            },
        )
        for x in rows
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    await session.execute(delete(PortalLink).where(PortalLink.id.in_([i.id for i in items])))
