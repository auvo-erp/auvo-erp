"""Auskunft und Löschung: Aufträge eines Kunden mit Bestätigungen und Lieferscheinen (seit 0.70)."""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from .approvals import WORD, forget_links
from .models import Order, OrderApproval, OrderFile, Shipment
from .shipping import label_files

_DOCUMENTS = {"confirmation": "Auftragsbestätigung", "delivery_note": "Lieferschein"}


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    orders = list(
        (
            await session.scalars(
                select(Order)
                .where(Order.party_id == party_id)
                .options(selectinload(Order.documents))
                .order_by(Order.order_date)
            )
        ).unique()
    )
    uploads: dict[uuid.UUID, list[core_api.PrivacyFile]] = {}
    for f in await session.scalars(
        select(OrderFile)
        .join(Order, Order.id == OrderFile.order_id)
        .where(Order.party_id == party_id)
        .order_by(OrderFile.created_at)
    ):
        uploads.setdefault(f.order_id, []).append(core_api.PrivacyFile(f.file_id, f.filename))
    approvals: dict[uuid.UUID, list[str]] = {}
    for a in await session.scalars(
        select(OrderApproval)
        .join(Order, Order.id == OrderApproval.order_id)
        .where(Order.party_id == party_id)
        .order_by(OrderApproval.version)
    ):
        parts = [f"Fassung {a.version}", a.sent_to and f"an {a.sent_to}"]
        if a.answered_at:
            day = core_api.format_date(a.answered_at)
            parts.append(f"{WORD[a.status]} von {a.answered_name} am {day}")
        parts.append(a.comment)
        approvals.setdefault(a.order_id, []).append(", ".join(p for p in parts if p))
    labels = await label_files(session, [o.id for o in orders])
    shipments: dict[uuid.UUID, list[str]] = {}
    for s in await session.scalars(
        select(Shipment)
        .join(Order, Order.id == Shipment.order_id)
        .where(Order.party_id == party_id)
        .order_by(Shipment.shipped_on)
    ):
        parts = [core_api.format_date(s.shipped_on), s.method_name, s.tracking_number, s.note]
        shipments.setdefault(s.order_id, []).append(", ".join(p for p in parts if p))
    return [
        core_api.PrivacyItem(
            o.id,
            f"Auftrag {o.number or '(Entwurf)'}",
            o.order_date,
            "none" if o.status == "draft" else "letter",
            {
                "Betrag": f"{core_api.format_money(o.total_gross)} €",
                "Betreff": o.subject,
                "Ihr Zeichen": o.customer_reference,
                "Lieferanschrift": o.delivery_address,
                "Notizen": o.notes,
                "Ordner": o.folder,
                "Sendungen": "; ".join(shipments.get(o.id, ())),
                "Freigaben": "; ".join(approvals.get(o.id, ())),
            },
            files=tuple(
                core_api.PrivacyFile(
                    d.file_id,
                    f"{_DOCUMENTS.get(d.kind, d.kind)}_"
                    f"{d.number or f'{o.number}_{d.revision}'}.pdf",
                )
                for d in o.documents
            )
            + tuple(uploads.get(o.id, ()))
            + tuple(
                core_api.PrivacyFile(f, f"Label_{o.number}_{i}.pdf")
                for i, f in enumerate(labels.get(o.id, ()), 1)
            ),
            entity_type="auftraege.order",
            blocker="läuft noch" if o.status in ("confirmed", "in_progress") else None,
        )
        for o in orders
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    await forget_links(session, [i.id for i in items])
    await session.execute(delete(Order).where(Order.id.in_([i.id for i in items])))
    for f in {f.id for i in items for f in i.files}:
        await core_api.delete_file(session, f)
