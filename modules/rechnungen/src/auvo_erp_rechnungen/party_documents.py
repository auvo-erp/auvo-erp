"""Festgeschriebene Rechnungen eines Kunden, z. B. als Anhang einer Mail (seit 0.76)."""

import uuid

from auvo_erp import core_api
from sqlalchemy import select

from . import service
from .models import Invoice


async def party_documents(session, party_id: uuid.UUID) -> list[core_api.PartyDocument]:
    rows = await session.scalars(
        select(Invoice)
        .where(Invoice.party_id == party_id, Invoice.pdf_file_id.is_not(None))
        .order_by(Invoice.invoice_date.desc())
        .limit(100)
    )
    return [
        core_api.PartyDocument(
            kind="rechnungen.invoice",
            id=x.id,
            label=service.title(x),
            number=x.number,
            subtitle=x.subject,
            day=x.invoice_date,
            path=f"/rechnungen/{x.id}",
            file_id=x.pdf_file_id,
        )
        for x in rows
    ]
