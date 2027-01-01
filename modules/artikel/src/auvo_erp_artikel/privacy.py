"""Auskunft: Artikelnummern und Einkaufspreise eines Lieferanten (seit 0.70). Sie gehen mit dem
Lieferanten und bleiben bei einer Sperre."""

import uuid

from auvo_erp import core_api
from sqlalchemy import delete, func, select

from .models import SupplierItem


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    count = await session.scalar(
        select(func.count()).select_from(SupplierItem).where(SupplierItem.party_id == party_id)
    )
    if not count:
        return []
    return [
        core_api.PrivacyItem(
            uuid.uuid5(party_id, "artikel"),
            f"Artikelnummern und Einkaufspreise ({count})",
            retention="attached",
            fields={"Inhalt": "Nummern des Lieferanten und zuletzt gezahlte Preise je Artikel"},
        )
    ]


async def erase(session, party_id: uuid.UUID, items) -> None:
    await session.execute(delete(SupplierItem).where(SupplierItem.party_id == party_id))
