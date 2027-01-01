"""Auskunft und Löschung: Wareneingänge eines Lieferanten (seit 0.70)."""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import delete, select

from .models import LagerReceipt


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    receipts = (
        await session.scalars(
            select(LagerReceipt)
            .where(LagerReceipt.party_id == party_id)
            .order_by(LagerReceipt.receipt_date)
        )
    ).unique()
    return [
        core_api.PrivacyItem(
            r.id,
            f"Wareneingang {r.number or '(Entwurf)'}",
            r.receipt_date,
            # gebucht: Grundlage der Bestandsbewertung
            "none" if r.status == "draft" else "document",
            {
                "Lieferschein": r.delivery_note,
                "Rechnung": r.invoice_number,
                "Notiz": r.note,
            },
            files=(core_api.PrivacyFile(r.file_id, r.file_name or "Lieferschein"),)
            if r.file_id
            else (),
            entity_type="lager.receipt",
        )
        for r in receipts
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    ids = [i.id for i in items]
    # Der Bestand bleibt, wie er ist: gelöscht wird nur der Beleg
    await session.execute(delete(LagerReceipt).where(LagerReceipt.id.in_(ids)))
    for f in {f.id for i in items for f in i.files}:
        await core_api.delete_file(session, f)
