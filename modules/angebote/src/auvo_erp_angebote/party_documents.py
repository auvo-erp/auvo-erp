"""Freigegebene Angebote eines Kunden, z. B. als Anhang einer Mail (seit 0.76)."""

import uuid

from auvo_erp import core_api
from sqlalchemy import select

from .models import Quote


async def party_documents(session, party_id: uuid.UUID) -> list[core_api.PartyDocument]:
    rows = await session.scalars(
        select(Quote)
        .where(
            Quote.party_id == party_id, Quote.pdf_file_id.is_not(None), Quote.status != "replaced"
        )
        .order_by(Quote.quote_date.desc())
        .limit(100)
    )
    return [
        core_api.PartyDocument(
            kind="angebote.quote",
            id=q.id,
            label="Angebot",
            number=q.number,
            subtitle=q.subject,
            day=q.quote_date,
            path=f"/angebote/{q.id}",
            file_id=q.pdf_file_id,
        )
        for q in rows
    ]
