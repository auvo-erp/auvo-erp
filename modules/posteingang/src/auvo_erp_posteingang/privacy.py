"""Auskunft und Löschung: empfangene und gespiegelte Mails eines Kunden (seit 0.70).

Gelöscht wird nur im ERP; im Postfach beim Mailanbieter bleiben sie liegen und müssen dort von Hand
weg (steht als weiterer Speicherort in der Löschung).
"""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import and_, delete, func, or_, select, update

from .models import IncomingAttachment, IncomingMessage


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    party = await core_api.get_party(session, party_id)
    if party is None:
        return []
    emails = {
        e.lower()
        for e in (party.email, party.invoice_email, *(c.email for c in party.contacts))
        if e
    }
    messages = list(
        await session.scalars(
            select(IncomingMessage)
            .where(
                or_(
                    IncomingMessage.party_id == party_id,
                    and_(
                        IncomingMessage.party_id.is_(None),
                        func.lower(IncomingMessage.sender_addr).in_(emails),
                    ),
                )
            )
            .order_by(IncomingMessage.received_at)
        )
    )
    files: dict[uuid.UUID, list[core_api.PrivacyFile]] = {}
    for a in await session.scalars(
        select(IncomingAttachment)
        .where(IncomingAttachment.message_id.in_([m.id for m in messages]))
        .order_by(IncomingAttachment.position)
    ):
        files.setdefault(a.message_id, []).append(core_api.PrivacyFile(a.file_id, a.filename))
    return [
        core_api.PrivacyItem(
            m.id,
            f"E-Mail „{m.subject or 'ohne Betreff'}“",
            (m.received_at or m.created_at).astimezone().date(),
            "correspondence",
            {
                "Von": " ".join(x for x in (m.sender_name, m.sender_addr) if x),
                "An": ", ".join(m.to_addrs),
                "Kopie": ", ".join(m.cc_addrs),
                "Betreff": m.subject,
                "Anhänge": ", ".join(f.filename for f in files.get(m.id, [])),
            },
            content=m.body_text or None,
            files=tuple(files.get(m.id, [])),
            entity_type="posteingang.message",
        )
        for m in messages
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    ids = [i.id for i in items]
    raw = await session.scalars(
        select(IncomingMessage.raw_file_id).where(
            IncomingMessage.id.in_(ids), IncomingMessage.raw_file_id.is_not(None)
        )
    )
    files = {f.id for i in items for f in i.files} | set(raw)
    await session.execute(delete(IncomingMessage).where(IncomingMessage.id.in_(ids)))
    for f in files:
        await core_api.delete_file(session, f)


async def detach(session, party_id: uuid.UUID) -> None:
    await session.execute(
        update(IncomingMessage)
        .where(IncomingMessage.suggestion_party_id == party_id)
        .values(suggestion_party_id=None)
    )
