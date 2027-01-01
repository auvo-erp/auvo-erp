"""Rechnungen zu Anlagegütern bleiben, solange das Gut im Verzeichnis steht (seit 0.71): Sie
belegen die Abschreibung, die Frist beginnt erst mit dem Abgang."""

import uuid
from collections.abc import Sequence
from datetime import date

from auvo_erp import core_api
from sqlalchemy import select

from .models import FixedAsset


async def hold(session, items: Sequence[core_api.PrivacyItem]) -> dict[uuid.UUID, tuple[date, str]]:
    ids = [i.id for i in items if i.entity_type == "eingangsrechnungen.invoice"]
    if not ids:
        return {}
    result: dict[uuid.UUID, tuple[date, str]] = {}
    for invoice_id, disposed in await session.execute(
        select(FixedAsset.invoice_id, FixedAsset.disposed_on).where(FixedAsset.invoice_id.in_(ids))
    ):
        day = disposed or date.today()
        if invoice_id not in result or day > result[invoice_id][0]:
            result[invoice_id] = (day, "gehört zu einem Anlagegut")
    return result
