"""Aufträge eines Kunden mit Auftragsbestätigung und Lieferschein (seit 0.76): als Anhang einer
Mail und um eine Mail am Auftrag abzulegen."""

import uuid

from auvo_erp import core_api
from sqlalchemy import select

from . import service
from .flow import KIND
from .models import Order, OrderDocument


async def party_documents(session, party_id: uuid.UUID) -> list[core_api.PartyDocument]:
    orders = list(
        await session.scalars(
            select(Order)
            .where(Order.party_id == party_id, Order.status != "cancelled")
            .order_by(Order.order_date.desc())
            .limit(100)
        )
    )
    latest: dict[tuple, OrderDocument] = {}
    for d in await session.scalars(
        select(OrderDocument)
        .where(OrderDocument.order_id.in_([o.id for o in orders]))
        .order_by(OrderDocument.revision)
    ):
        if d.cancelled_at is None:
            # nur die neueste Fassung, von Lieferscheinen mit Nummer (seit 0.84) jeden
            latest[d.order_id, d.kind, d.number] = d
    out = []
    for o in orders:
        out.append(
            core_api.PartyDocument(
                kind=KIND,
                id=o.id,
                label="Auftrag",
                number=o.number,
                subtitle=o.subject,
                day=o.order_date,
                path=f"/auftraege/{o.id}",
            )
        )
        out += [
            core_api.PartyDocument(
                kind=f"auftraege.{d.kind}",
                id=d.id,
                label=service.TITLES[d.kind],
                number=d.number or o.number,
                subtitle=o.subject,
                day=d.created_at.astimezone().date(),
                path=f"/auftraege/{o.id}?tab=documents",
                file_id=d.file_id,
            )
            for (order_id, _, _), d in latest.items()
            if order_id == o.id
        ]
    return out
