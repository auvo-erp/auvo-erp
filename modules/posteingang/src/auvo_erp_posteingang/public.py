"""Öffentliche Schnittstelle für andere Module (seit 0.68), z. B. für Aufgaben zu einer Mail.

Jeder sieht nur sein eigenes Postfach; deshalb braucht jede Abfrage den Benutzer.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import service
from .clients import MailboxError
from .models import IncomingAttachment, IncomingMessage, MailAccountConfig, MailboxFolder

__all__ = ["MailFile", "MailInfo", "MessageInfo", "get_mail", "get_message", "mark_done"]


log = logging.getLogger("auvo_erp.posteingang")


@dataclass(frozen=True)
class MessageInfo:
    id: uuid.UUID
    subject: str | None
    party_id: uuid.UUID | None


async def get_message(
    session: AsyncSession, user_id: uuid.UUID, message_id: uuid.UUID
) -> MessageInfo | None:
    """Mail aus dem Postfach dieses Benutzers; fremde und unbekannte: None."""
    row = (
        await session.execute(
            select(IncomingMessage.id, IncomingMessage.subject, IncomingMessage.party_id)
            .join(MailAccountConfig, MailAccountConfig.id == IncomingMessage.account_id)
            .where(IncomingMessage.id == message_id, MailAccountConfig.user_id == user_id)
        )
    ).first()
    return MessageInfo(*row) if row else None


@dataclass(frozen=True)
class MailFile:
    id: uuid.UUID  # Anhang
    file_id: uuid.UUID  # für `core_api.read_file`
    filename: str
    content_type: str
    size: int
    sha256: str
    is_inline: bool = False  # Bild im Text, z. B. Logo der Signatur (seit 0.83)


@dataclass(frozen=True)
class MailInfo:
    id: uuid.UUID
    sender: str | None  # „Name <adresse>“
    subject: str | None
    received_at: datetime | None
    party_id: uuid.UUID | None
    received: bool  # empfangen, nicht selbst geschrieben und kein Entwurf
    files: list[MailFile]


async def _own(
    session: AsyncSession, user_id: uuid.UUID, message_id: uuid.UUID
) -> tuple[IncomingMessage, MailAccountConfig] | None:
    row = (
        await session.execute(
            select(IncomingMessage, MailAccountConfig)
            .join(MailAccountConfig, MailAccountConfig.id == IncomingMessage.account_id)
            .where(IncomingMessage.id == message_id, MailAccountConfig.user_id == user_id)
        )
    ).first()
    return (row[0], row[1]) if row else None


async def get_mail(
    session: AsyncSession, user_id: uuid.UUID, message_id: uuid.UUID
) -> MailInfo | None:
    """Mail mit ihren Anhängen aus dem Postfach dieses Benutzers (seit 0.77), sonst None."""
    own = await _own(session, user_id, message_id)
    if own is None:
        return None
    msg, account = own
    box = await session.get(MailboxFolder, msg.mailbox_id) if msg.mailbox_id else None
    attachments = list(
        await session.scalars(
            select(IncomingAttachment)
            .where(IncomingAttachment.message_id == msg.id)
            .order_by(IncomingAttachment.position)
        )
    )
    infos = await core_api.file_infos(session, [a.file_id for a in attachments])
    sender = msg.sender_addr
    if msg.sender_name and sender:
        sender = f"{msg.sender_name} <{sender}>"
    return MailInfo(
        id=msg.id,
        sender=sender,
        subject=msg.subject,
        received_at=msg.received_at,
        party_id=msg.party_id,
        received=not service.is_own(account, msg)
        and (box is None or box.role not in ("drafts", "sent")),
        files=[
            MailFile(
                a.id,
                a.file_id,
                a.filename,
                a.content_type,
                a.size,
                infos[a.file_id].sha256,
                a.is_inline,
            )
            for a in attachments
            if a.file_id in infos
        ],
    )


async def mark_done(
    session: AsyncSession,
    settings,
    user_id: uuid.UUID,
    message_id: uuid.UUID,
    *,
    party_id: uuid.UUID | None = None,
) -> None:
    """Mail als gelesen kennzeichnen und, wenn sie noch niemandem gehört, diesem Kunden oder
    Lieferanten zuordnen (seit 0.77). Speichert nicht selbst; ein Fehler am Mailserver wird nur
    vermerkt."""
    own = await _own(session, user_id, message_id)
    if own is None:
        return
    msg, _account = own
    if party_id and msg.party_id is None and not await core_api.party_locked(session, party_id):
        msg.party_id, msg.suggestion_party_id = party_id, None
    if not msg.seen:
        try:
            await service.set_flags(settings, session, msg, seen=True)
        except MailboxError as exc:
            log.warning("Mail nicht als gelesen markiert: %s", exc)
