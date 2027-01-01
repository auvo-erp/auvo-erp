"""Schriftverkehr und Belege eines Kunden über alle Module (seit 0.76).

Module melden an:
- `ctx.add_correspondence(…)`: Schriftstücke eines Kunden, z. B. Mails aus dem eigenen Postfach;
- `ctx.add_party_documents(…)`: Belege eines Kunden, z. B. um ihr PDF an eine Mail zu hängen.

Briefe und die Mails aus dem Postausgang liefert der Kern selbst.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Literal

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .access.registry import has_permission
from .auth.deps import AuthContext
from .files.models import StoredFile
from .letters.models import Letter
from .mail.models import MailAttachment, OutboxMail
from .modules.tenant import active_modules
from .parties.models import Contact, Party
from .search import like_pattern

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CorrespondenceItem:
    """Ein Schriftstück. `kind`: letter und mail (Kern) oder `<modul>.<name>`."""

    kind: str
    id: uuid.UUID
    at: datetime
    direction: Literal["in", "out"]
    title: str
    who: str | None = None  # Absender bzw. Empfänger
    path: str | None = None  # eigene Seite, sonst klappt die Karte auf
    status: str | None = None  # Postausgang: Stand der Mail
    error: str | None = None
    attachments: int = 0
    # Message-ID ohne spitze Klammern: dieselbe Mail aus zwei Quellen erscheint einmal
    message_id: str | None = None


@dataclass(frozen=True)
class CorrespondenceScope:
    q: str = ""
    limit: int = 50


@dataclass(frozen=True)
class PartyDocument:
    """Ein Beleg des Kunden. Ohne `file_id` gibt es (noch) kein PDF zum Anhängen."""

    kind: str  # <modul>.<name>, wie im Belegfluss
    id: uuid.UUID
    label: str  # „Rechnung“, „Auftragsbestätigung“ …
    number: str | None = None
    subtitle: str | None = None
    day: date | None = None
    path: str | None = None
    file_id: uuid.UUID | None = None


CorrespondenceFn = Callable[
    [AsyncSession, AuthContext, uuid.UUID, CorrespondenceScope],
    Awaitable[Sequence[CorrespondenceItem]],
]
PartyDocumentsFn = Callable[[AsyncSession, uuid.UUID], Awaitable[Sequence[PartyDocument]]]


@dataclass(frozen=True)
class Source:
    module: str
    permission: str
    fn: Callable


CORRESPONDENCE: dict[str, Source] = {}
DOCUMENTS: dict[str, Source] = {}


def plain_message_id(value: str | None) -> str | None:
    return (value or "").strip().strip("<>").strip() or None


async def party_locked(session: AsyncSession, party_id: uuid.UUID) -> bool:
    """Gesperrt (Datenschutz-Center): keine neuen Daten an diesem Kunden."""
    return await session.scalar(select(Party.locked_at).where(Party.id == party_id)) is not None


async def _letters(
    session: AsyncSession, party_id: uuid.UUID, scope: CorrespondenceScope
) -> list[CorrespondenceItem]:
    stmt = (
        select(Letter, Contact.first_name, Contact.last_name)
        .outerjoin(Contact, Contact.id == Letter.contact_id)
        .where(Letter.party_id == party_id)
    )
    if scope.q:
        like = like_pattern(scope.q)
        stmt = stmt.where(or_(Letter.subject.ilike(like), Letter.body.ilike(like)))
    rows = await session.execute(
        stmt.order_by(Letter.letter_date.desc(), Letter.created_at.desc()).limit(scope.limit)
    )
    out = []
    for letter, first, last in rows:
        # Brief von heute mit seiner Uhrzeit, vor- oder nachdatierte ans Ende ihres Tages
        created = letter.created_at.astimezone()
        same_day = created.date() == letter.letter_date
        at = created if same_day else datetime.combine(letter.letter_date, time(12), tzinfo=UTC)
        out.append(
            CorrespondenceItem(
                kind="letter",
                id=letter.id,
                at=at,
                direction="out",
                title=letter.subject,
                who=" ".join(x for x in (first, last) if x) or None,
            )
        )
    return out


async def _mails(
    session: AsyncSession, party_id: uuid.UUID, scope: CorrespondenceScope
) -> list[CorrespondenceItem]:
    count = (
        select(func.count(MailAttachment.id))
        .where(MailAttachment.mail_id == OutboxMail.id)
        .scalar_subquery()
    )
    stmt = select(OutboxMail, count).where(OutboxMail.party_id == party_id)
    if scope.q:
        like = like_pattern(scope.q)
        stmt = stmt.where(
            or_(
                OutboxMail.subject.ilike(like),
                OutboxMail.body_text.ilike(like),
                cast(OutboxMail.to_addrs, Text).ilike(like),
            )
        )
    rows = await session.execute(stmt.order_by(OutboxMail.created_at.desc()).limit(scope.limit))
    return [
        CorrespondenceItem(
            kind="mail",
            id=m.id,
            at=m.created_at,
            direction="out",
            title=m.subject,
            who=", ".join(m.to_addrs),
            status=m.status,
            error=m.last_error if m.status != "sent" else None,
            attachments=n,
            message_id=plain_message_id(m.message_id),
        )
        for m, n in rows
    ]


async def correspondence(
    session: AsyncSession, auth: AuthContext, party_id: uuid.UUID, q: str, limit: int
) -> tuple[list[CorrespondenceItem], bool]:
    """Schriftstücke eines Kunden, neueste zuerst, und ob es mehr gibt."""
    # Jede Quelle liefert eines mehr als nötig: daran ist zu erkennen, ob noch etwas folgt
    scope = CorrespondenceScope(q=q.strip(), limit=limit + 1)
    found = [*await _letters(session, party_id, scope), *await _mails(session, party_id, scope)]
    active = await active_modules(session)
    for key, source in CORRESPONDENCE.items():
        if source.module not in active or not has_permission(auth.permissions, source.permission):
            continue
        try:
            async with session.begin_nested():  # ein Fehler darf die übrigen nicht stören
                found += await source.fn(session, auth, party_id, scope)
        except Exception:
            log.exception("Schriftverkehr: %s fehlgeschlagen", key)
    seen: set[str] = set()
    items = []
    for item in found:  # Quellen des Kerns stehen vorn und gewinnen
        if item.message_id:
            if item.message_id in seen:
                continue
            seen.add(item.message_id)
        items.append(item)
    items.sort(key=lambda i: i.at, reverse=True)
    return items[:limit], len(found) > limit


async def party_documents(
    session: AsyncSession, auth: AuthContext, party_id: uuid.UUID
) -> list[PartyDocument]:
    """Belege und Briefe eines Kunden mit Leserecht, neueste zuerst; bei Gesperrten keine."""
    if await party_locked(session, party_id):
        return []
    out: list[PartyDocument] = []
    active = await active_modules(session)
    for source in DOCUMENTS.values():
        if source.module in active and has_permission(auth.permissions, source.permission):
            out += await source.fn(session, party_id)
    if has_permission(auth.permissions, "parties.read"):
        letters = await session.scalars(
            select(Letter)
            .where(Letter.party_id == party_id)
            .order_by(Letter.letter_date.desc())
            .limit(100)
        )
        out += [
            PartyDocument(
                kind="letter",
                id=x.id,
                label="Brief",
                subtitle=x.subject,
                day=x.letter_date,
                file_id=x.file_id,
            )
            for x in letters
        ]
    return sorted(out, key=lambda d: d.day or date.min, reverse=True)


async def file_names(session: AsyncSession, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, tuple]:
    rows = await session.execute(
        select(StoredFile.id, StoredFile.filename, StoredFile.size).where(StoredFile.id.in_(ids))
    )
    return {i: (name, size) for i, name, size in rows}


@dataclass(frozen=True)
class SentMail:
    """Mail aus dem Postausgang, z. B. eine verschickte Rechnung."""

    id: uuid.UUID
    party_id: uuid.UUID | None
    message_id: str
    from_address: str | None
    to_addrs: list[str]
    subject: str
    body_text: str
    at: datetime


async def sent_mails(session: AsyncSession, message_ids: Sequence[str]) -> list[SentMail]:
    """Kundenmails aus dem Postausgang zu Message-IDs (ohne spitze Klammern)."""
    rows = await session.scalars(
        select(OutboxMail)
        .join(Party, Party.id == OutboxMail.party_id)
        .where(
            OutboxMail.message_id.in_([f"<{i}>" for i in message_ids]),
            OutboxMail.kind == "external",
            Party.locked_at.is_(None),
        )
    )
    return [
        SentMail(
            id=m.id,
            party_id=m.party_id,
            message_id=plain_message_id(m.message_id) or "",
            from_address=m.from_address,
            to_addrs=list(m.to_addrs),
            subject=m.subject,
            body_text=m.body_text,
            at=m.sent_at or m.created_at,
        )
        for m in rows
    ]
