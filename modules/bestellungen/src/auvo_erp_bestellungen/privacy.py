"""Auskunft und Löschung: Bestellungen bei einem Lieferanten."""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import delete, select

from .models import PurchaseOrder


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    orders = await session.scalars(
        select(PurchaseOrder)
        .where(PurchaseOrder.party_id == party_id)
        .order_by(PurchaseOrder.order_date)
    )
    return [
        core_api.PrivacyItem(
            o.id,
            f"Bestellung {o.number or '(Entwurf)'}",
            o.order_date,
            "none" if o.number is None else "letter",
            {
                "Betrag netto": f"{core_api.format_money(o.total_net)} €",
                "Nummer beim Lieferanten": o.supplier_reference,
                "Hinweis": o.message,
                "Notizen": o.notes,
            },
            files=(core_api.PrivacyFile(o.file_id, f"Bestellung_{o.number}.pdf"),)
            if o.file_id
            else (),
            entity_type="bestellungen.order",
            blocker="Lieferung ist noch offen" if o.status in ("ordered", "partial") else None,
        )
        for o in orders
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    await session.execute(delete(PurchaseOrder).where(PurchaseOrder.id.in_([i.id for i in items])))
    for f in {f.id for i in items for f in i.files}:
        await core_api.delete_file(session, f)
