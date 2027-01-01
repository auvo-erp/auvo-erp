"""REST-API Posteingang: /api/posteingang/… — immer nur das eigene Postfach des Benutzers.

Lesen mit `posteingang.read`, Verwalten (Zugangsdaten, Flags, Senden) mit
`posteingang.write`. Das Passwort wird nie zurückgegeben.
"""

import logging
import uuid
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote

from auvo_erp import core_api
from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, EmailStr, Field, TypeAdapter, ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from . import service
from .clients import MailboxError
from .models import (
    PASSWORD_PURPOSE,
    IncomingAttachment,
    IncomingMessage,
    MailAccountConfig,
    MailboxFolder,
    MessageLink,
)
from .settings import PosteingangSettings

log = logging.getLogger("auvo_erp.posteingang")
_EMAIL = TypeAdapter(EmailStr)
READ = [core_api.require("posteingang.read")]
WRITE = [core_api.require("posteingang.write")]

router = APIRouter(tags=["Posteingang"])  # Pfad /api/posteingang/… setzt der Kern


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


# ---------- Schemas ----------


class AccountOut(BaseModel):
    configured: bool
    email_address: str | None = None
    username: str | None = None
    protocol: str = "auto"
    connected_protocol: str | None = None
    host: str | None = None
    imap_port: int = 993
    smtp_port: int = 587
    jmap_url: str | None = None
    has_password: bool = False
    signature: str | None = None
    enabled: bool = True
    last_sync_at: datetime | None = None
    last_error: str | None = None


class AccountIn(BaseModel):
    email_address: str = Field(min_length=3, max_length=254)
    username: str = Field(min_length=1, max_length=254)
    protocol: str = Field("auto", pattern="^(auto|jmap|imap)$")
    host: str = Field(min_length=1, max_length=255)
    imap_port: int = Field(993, ge=1, le=65535)
    smtp_port: int = Field(587, ge=1, le=65535)
    jmap_url: str | None = Field(None, max_length=500)
    password: str | None = Field(None, max_length=500)
    signature: str | None = Field(None, max_length=2000)
    enabled: bool = True


class TestOut(BaseModel):
    ok: bool
    protocol: str
    mailboxes: int


class MailboxOut(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None = None
    name: str
    role: str
    unread: int


class MailboxCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    parent_id: uuid.UUID | None = None


class MailboxPatchIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    parent_id: uuid.UUID | None = None
    move_parent: bool = False


class AttachmentOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size: int
    is_inline: bool
    cid: str | None = None


class MessageItem(BaseModel):
    id: uuid.UUID
    mailbox_id: uuid.UUID | None = None
    mailbox_name: str | None = None
    mailbox_role: str | None = None
    sender_addr: str | None = None
    sender_name: str | None = None
    subject: str | None = None
    received_at: datetime | None = None
    seen: bool
    flagged: bool
    answered: bool
    status: str
    party_id: uuid.UUID | None = None
    party_name: str | None = None
    contact_id: uuid.UUID | None = None
    suggestion_party_id: uuid.UUID | None = None
    suggestion_party_name: str | None = None
    attachments: int


class MessageDetail(MessageItem):
    to_addrs: list[str]
    cc_addrs: list[str]
    bcc_addrs: list[str]
    body_text: str
    body_html: str | None = None
    size: int
    files: list[AttachmentOut]
    forward_address: str | None = None
    my_email: str | None = None
    message_id_header: str | None = None
    in_reply_to: str | None = None


class FlagsIn(BaseModel):
    seen: bool | None = None
    flagged: bool | None = None
    status: str | None = Field(None, pattern="^(read|archived|ignored)$")


class PartyIn(BaseModel):
    party_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    accept_suggestion: bool = False


class MoveIn(BaseModel):
    mailbox_id: uuid.UUID


class DocRef(BaseModel):
    kind: str = Field(max_length=60)
    id: uuid.UUID


class ComposeIn(BaseModel):
    """Neue Mail, Antwort, Weiterleitung oder weitergeschriebener Entwurf. Der Text geht so
    hinaus, wie er hier steht (Signatur und Zitat setzt das Formular)."""

    action: Literal["send", "draft"]
    kind: Literal["new", "reply", "forward"] = "new"
    original_id: uuid.UUID | None = None  # beantwortete oder weitergeleitete Mail
    draft_id: uuid.UUID | None = None  # wird ersetzt bzw. nach dem Senden gelöscht
    party_id: uuid.UUID | None = None  # Kunde, aus dessen Akte geschrieben wird
    to: list[str] = Field(default_factory=list, max_length=20)
    cc: list[str] = Field(default_factory=list, max_length=20)
    bcc: list[str] = Field(default_factory=list, max_length=20)
    subject: str = Field("", max_length=900)
    body: str = Field("", max_length=500000)
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    documents: list[DocRef] = Field(default_factory=list, max_length=20)


class ComposeOut(BaseModel):
    # gesendete Mail bzw. Entwurf; leer: gesendet, die Kopie holt der nächste Abgleich
    id: uuid.UUID | None


class ThreadItem(BaseModel):
    id: uuid.UUID
    at: datetime | None
    direction: str  # in | out
    who: str
    subject: str
    text: str
    path: str | None = None  # leer: aus dem ERP verschickt, liegt in der Kundenakte
    current: bool = False


class LinkOut(BaseModel):
    kind: str
    id: uuid.UUID
    label: str
    number: str | None
    subtitle: str | None
    path: str
    status: str


class MessageList(BaseModel):
    items: list[MessageItem]
    total: int
    unread: int


class StatsOut(BaseModel):
    unread: int


# ---------- Konto ----------


def _account_out(account: MailAccountConfig | None, me_email: str) -> AccountOut:
    if account is None:
        domain = me_email.rsplit("@", 1)[-1] if "@" in me_email else ""
        return AccountOut(
            configured=False,
            email_address=me_email,
            username=me_email,
            host=f"mail.{domain}" if domain else "",
            has_password=False,
        )
    return AccountOut(
        configured=True,
        email_address=account.email_address,
        username=account.username,
        protocol=account.protocol,
        connected_protocol=account.connected_protocol,
        host=account.host,
        imap_port=account.imap_port,
        smtp_port=account.smtp_port,
        jmap_url=account.jmap_url,
        has_password=bool(account.password_encrypted),
        signature=account.signature,
        enabled=account.enabled,
        last_sync_at=account.last_sync_at,
        last_error=account.last_error,
    )


@router.get("/account", response_model=AccountOut, dependencies=READ)
async def get_account(session: core_api.Session, auth: core_api.Auth) -> AccountOut:
    account = await service.get_account(session, auth.user_id)
    return _account_out(account, auth.email)


@router.put("/account", response_model=AccountOut, dependencies=WRITE)
async def put_account(
    data: AccountIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> AccountOut:
    settings = request.app.state.settings
    account = await service.get_account(session, auth.user_id)
    if account is None:
        account = MailAccountConfig(
            user_id=auth.user_id,
            password_encrypted="",
        )
        session.add(account)
    jmap_url = data.jmap_url.strip() if data.jmap_url else ""
    if account.password_encrypted and not data.password:
        before = (account.host, account.imap_port, account.smtp_port, account.jmap_url or "")
        if (data.host.strip(), data.imap_port, data.smtp_port, jmap_url) != before:
            # sonst ginge das gespeicherte Passwort beim nächsten Abruf an den neuen Server
            raise _unprocessable("Server geändert: Bitte das Passwort neu eingeben")
    account.email_address = data.email_address.strip()
    account.username = data.username.strip()
    account.protocol = data.protocol
    account.host = data.host.strip()
    account.imap_port = data.imap_port
    account.smtp_port = data.smtp_port
    if jmap_url and not jmap_url.lower().startswith("https://"):
        # Benutzername und Passwort gehen per Basic-Auth mit: nur verschlüsselt
        raise _unprocessable("Die JMAP-Adresse muss mit https:// beginnen")
    account.jmap_url = jmap_url or None
    account.enabled = data.enabled
    account.signature = data.signature.strip() or None if data.signature else None
    if data.password:
        account.password_encrypted = core_api.encrypt_text(
            settings, PASSWORD_PURPOSE, data.password
        )
    elif not account.password_encrypted:
        raise _unprocessable("Passwort fehlt: Bitte das Postfach-Passwort eingeben")
    await session.flush()
    await session.commit()
    return _account_out(account, auth.email)


@router.post("/account/test", response_model=TestOut, dependencies=WRITE)
async def test_account(request: Request, session: core_api.Session, auth: core_api.Auth) -> TestOut:
    account = await service.get_account(session, auth.user_id)
    if account is None:
        raise _unprocessable("Noch kein Postfach eingerichtet")
    try:
        proto, count = await service.test_connection(request.app.state.settings, account)
    except MailboxError as exc:
        account.last_error = str(exc)
        await session.commit()
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return TestOut(ok=True, protocol=proto, mailboxes=count)


@router.post("/account/fetch", response_model=StatsOut, dependencies=WRITE)
async def fetch_account(
    request: Request, session: core_api.Session, auth: core_api.Auth
) -> StatsOut:
    account = await service.get_account(session, auth.user_id)
    if account is None:
        raise _unprocessable("Noch kein Postfach eingerichtet")
    try:
        await service.sync_account(request.app.state.settings, session, account)
    except MailboxError as exc:
        fresh = await service.get_account(session, auth.user_id)
        if fresh is not None:
            fresh.last_error = str(exc)
            await session.commit()
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    unread = await _unread(session, auth)
    return StatsOut(unread=unread)


# ---------- Postfächer und Nachrichten ----------


async def _own_account(session: core_api.Session, auth: core_api.Auth) -> MailAccountConfig | None:
    return await service.get_account(session, auth.user_id)


@router.post("/mailboxes/{box_id}/empty", dependencies=WRITE)
async def empty_mailbox(
    box_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> dict:
    """Spam oder Papierkorb endgültig leeren (serverseitig und lokal)."""
    account = await _own_account(session, auth)
    if account is None:
        raise _unprocessable("Noch kein Postfach eingerichtet")
    box = await _own_box(session, account.id, box_id)
    if box.role not in ("junk", "trash"):
        raise _unprocessable("Nur Spam und Papierkorb lassen sich leeren")
    try:
        deleted = await service.empty_mailbox(request.app.state.settings, session, box)
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    core_api.record_event(
        session,
        action="posteingang.mailbox_emptied",
        summary=f"Ordner „{box.name}“ geleert ({deleted} Mails)",
        entity_type="posteingang.mailbox",
        entity_id=box.id,
    )
    await session.commit()
    return {"deleted": deleted}


@router.get("/mailboxes", response_model=list[MailboxOut], dependencies=READ)
async def list_mailboxes(session: core_api.Session, auth: core_api.Auth) -> list[MailboxOut]:
    account = await _own_account(session, auth)
    if account is None:
        return []
    boxes = (
        await session.scalars(
            select(MailboxFolder)
            .where(MailboxFolder.account_id == account.id)
            .order_by(MailboxFolder.name)
        )
    ).all()
    unread = dict(
        (
            await session.execute(
                select(IncomingMessage.mailbox_id, func.count(IncomingMessage.id))
                .where(
                    IncomingMessage.account_id == account.id,
                    IncomingMessage.seen.is_(False),
                )
                .group_by(IncomingMessage.mailbox_id)
            )
        ).all()
    )
    by_server = {b.server_id: b.id for b in boxes}
    return [
        MailboxOut(
            id=b.id,
            parent_id=by_server.get(b.parent_server_id or ""),
            name=b.name,
            role=b.role,
            unread=int(unread.get(b.id, 0)),
        )
        for b in boxes
    ]


async def _own_box(
    session: core_api.Session, account_id: uuid.UUID, box_id: uuid.UUID
) -> MailboxFolder:
    box = await session.get(MailboxFolder, box_id)
    if box is None or box.account_id != account_id:
        raise _unprocessable("Ordner nicht gefunden")
    return box


@router.post(
    "/mailboxes", response_model=MailboxOut, status_code=status.HTTP_201_CREATED, dependencies=WRITE
)
async def create_mailbox(
    data: MailboxCreateIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> MailboxOut:
    account = await _own_account(session, auth)
    if account is None:
        raise _unprocessable("Noch kein Postfach eingerichtet")
    parent = await _own_box(session, account.id, data.parent_id) if data.parent_id else None
    try:
        box = await service.create_mailbox(
            request.app.state.settings, session, account, data.name, parent
        )
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    boxes = await list_mailboxes(session, auth)
    return next(b for b in boxes if b.id == box.id)


@router.patch("/mailboxes/{box_id}", response_model=MailboxOut, dependencies=WRITE)
async def patch_mailbox(
    box_id: uuid.UUID,
    data: MailboxPatchIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> MailboxOut:
    account = await _own_account(session, auth)
    if account is None:
        raise _unprocessable("Noch kein Postfach eingerichtet")
    box = await _own_box(session, account.id, box_id)
    parent = await _own_box(session, account.id, data.parent_id) if data.parent_id else None
    try:
        await service.rename_mailbox(
            request.app.state.settings,
            session,
            box,
            name=data.name,
            parent=parent,
            move_parent=data.move_parent,
        )
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    boxes = await list_mailboxes(session, auth)
    return next(b for b in boxes if b.id == box.id)


@router.delete("/mailboxes/{box_id}", dependencies=WRITE)
async def delete_mailbox(
    box_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> dict:
    account = await _own_account(session, auth)
    if account is None:
        raise _unprocessable("Noch kein Postfach eingerichtet")
    box = await _own_box(session, account.id, box_id)
    try:
        await service.delete_mailbox(request.app.state.settings, session, box)
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return {"ok": True}


async def _unread(session: core_api.Session, auth: core_api.Auth) -> int:
    account = await _own_account(session, auth)
    if account is None:
        return 0
    return int(
        await session.scalar(
            select(func.count(IncomingMessage.id)).where(
                IncomingMessage.account_id == account.id,
                IncomingMessage.seen.is_(False),
            )
        )
        or 0
    )


@router.get("/stats", response_model=StatsOut, dependencies=READ)
async def stats(session: core_api.Session, auth: core_api.Auth) -> StatsOut:
    return StatsOut(unread=await _unread(session, auth))


async def _party_names(session: core_api.Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    out: dict[uuid.UUID, str] = {}
    for pid in ids:
        if pid is None:
            continue
        party = await core_api.get_party(session, pid)
        if party:
            out[pid] = party.display_name
    return out


async def _item(
    session: core_api.Session,
    msg: IncomingMessage,
    box_name: str | None,
    counts: dict[uuid.UUID, int],
    names: dict[uuid.UUID, str],
    box_role: str | None = None,
) -> MessageItem:
    return MessageItem(
        id=msg.id,
        mailbox_id=msg.mailbox_id,
        mailbox_name=box_name,
        mailbox_role=box_role,
        sender_addr=msg.sender_addr,
        sender_name=msg.sender_name,
        subject=msg.subject,
        received_at=msg.received_at,
        seen=msg.seen,
        flagged=msg.flagged,
        answered=msg.answered,
        status=msg.status,
        party_id=msg.party_id,
        party_name=names.get(msg.party_id) if msg.party_id else None,
        contact_id=msg.contact_id,
        suggestion_party_id=msg.suggestion_party_id,
        suggestion_party_name=names.get(msg.suggestion_party_id)
        if msg.suggestion_party_id
        else None,
        attachments=counts.get(msg.id, 0),
    )


@router.get("/messages", response_model=MessageList, dependencies=READ)
async def list_messages(
    session: core_api.Session,
    auth: core_api.Auth,
    mailbox_id: uuid.UUID | None = None,
    party_id: uuid.UUID | None = None,
    status_filter: str | None = Query(None, alias="status"),
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> MessageList:
    account = await _own_account(session, auth)
    if account is None:
        return MessageList(items=[], total=0, unread=0)
    stmt = select(IncomingMessage).where(IncomingMessage.account_id == account.id)
    if mailbox_id:
        stmt = stmt.where(IncomingMessage.mailbox_id == mailbox_id)
    if party_id:
        stmt = stmt.where(IncomingMessage.party_id == party_id)
    if status_filter:
        stmt = stmt.where(IncomingMessage.status == status_filter)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            IncomingMessage.subject.ilike(like) | IncomingMessage.sender_addr.ilike(like)
        )
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = (
        await session.scalars(
            stmt.order_by(
                IncomingMessage.received_at.desc().nulls_last(), IncomingMessage.created_at.desc()
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    counts = await service.attachment_counts(session, [m.id for m in rows])
    box_ids = {m.mailbox_id for m in rows if m.mailbox_id}
    boxes = {}
    if box_ids:
        boxes = {
            b.id: (b.name, b.role)
            for b in (
                await session.scalars(select(MailboxFolder).where(MailboxFolder.id.in_(box_ids)))
            ).all()
        }
    party_ids = {p for m in rows for p in (m.party_id, m.suggestion_party_id) if p}
    names = await _party_names(session, party_ids)
    return MessageList(
        items=[
            await _item(
                session,
                m,
                boxes.get(m.mailbox_id, (None, None))[0] if m.mailbox_id else None,
                counts,
                names,
                box_role=boxes.get(m.mailbox_id, (None, None))[1] if m.mailbox_id else None,
            )
            for m in rows
        ],
        total=total,
        unread=await _unread(session, auth),
    )


async def _own_message(
    session: core_api.Session, auth: core_api.Auth, message_id: uuid.UUID
) -> IncomingMessage:
    account = await _own_account(session, auth)
    msg = await session.get(IncomingMessage, message_id)
    if account is None or msg is None or msg.account_id != account.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mail nicht gefunden")
    return msg


@router.get("/messages/{message_id}", response_model=MessageDetail, dependencies=READ)
async def get_message(
    message_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> MessageDetail:
    msg = await _own_message(session, auth, message_id)
    atts = (
        await session.scalars(
            select(IncomingAttachment)
            .where(IncomingAttachment.message_id == msg.id)
            .order_by(IncomingAttachment.position)
        )
    ).all()
    box_name = None
    box_role = None
    if msg.mailbox_id:
        box = await session.get(MailboxFolder, msg.mailbox_id)
        box_name = box.name if box else None
        box_role = box.role if box else None
    names = await _party_names(session, {p for p in (msg.party_id, msg.suggestion_party_id) if p})
    mod = await core_api.module_settings(session, request.app.state.settings, PosteingangSettings)
    base = await _item(session, msg, box_name, {msg.id: len(atts)}, names, box_role=box_role)
    return MessageDetail(
        **base.model_dump(),
        to_addrs=list(msg.to_addrs or []),
        cc_addrs=list(msg.cc_addrs or []),
        bcc_addrs=list(msg.bcc_addrs or []),
        body_text=msg.body_text or "",
        body_html=msg.body_html,
        size=msg.size,
        files=[
            AttachmentOut(
                id=a.id,
                filename=a.filename,
                content_type=a.content_type,
                size=a.size,
                is_inline=a.is_inline,
                cid=a.cid,
            )
            for a in atts
        ],
        forward_address=mod.forward_invoice_address,
        my_email=auth.email,
        message_id_header=msg.message_id_header,
        in_reply_to=msg.in_reply_to,
    )


def _download(filename: str, data: bytes) -> Response:
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/messages/{message_id}/attachments/{attachment_id}", dependencies=READ)
async def download_attachment(
    message_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> Response:
    await _own_message(session, auth, message_id)
    att = await session.get(IncomingAttachment, attachment_id)
    if att is None or att.message_id != message_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Anhang nicht gefunden")
    info, data = await core_api.read_file(session, request.app.state.settings, att.file_id)
    return _download(info.filename, data)


INLINE_IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")


@router.get("/messages/{message_id}/attachments/{attachment_id}/inline", dependencies=READ)
async def inline_attachment(
    message_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> Response:
    """Inline-Bild (cid) für die HTML-Vorschau als Bild ausliefern — nur Rasterbilder, kein SVG."""
    await _own_message(session, auth, message_id)
    att = await session.get(IncomingAttachment, attachment_id)
    if att is None or att.message_id != message_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Anhang nicht gefunden")
    if att.content_type not in INLINE_IMAGE_TYPES:
        raise _unprocessable("Kein Bild oder kein unterstütztes Format (PNG, JPEG, GIF, WebP)")
    info, data = await core_api.read_file(session, request.app.state.settings, att.file_id)
    return Response(
        content=data,
        media_type=info.content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/messages/{message_id}/raw", dependencies=READ)
async def download_raw(
    message_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> Response:
    msg = await _own_message(session, auth, message_id)
    if msg.raw_file_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rohmail nicht gespeichert")
    info, data = await core_api.read_file(session, request.app.state.settings, msg.raw_file_id)
    return _download(info.filename, data)


@router.patch("/messages/{message_id}/flags", response_model=MessageDetail, dependencies=WRITE)
async def patch_flags(
    message_id: uuid.UUID,
    data: FlagsIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> MessageDetail:
    msg = await _own_message(session, auth, message_id)
    try:
        await service.set_flags(
            request.app.state.settings, session, msg, seen=data.seen, flagged=data.flagged
        )
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    if data.status:
        msg.status = data.status
    await session.commit()
    return await get_message(message_id, request, session, auth)


@router.patch("/messages/{message_id}/party", response_model=MessageDetail, dependencies=WRITE)
async def patch_party(
    message_id: uuid.UUID,
    data: PartyIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> MessageDetail:
    msg = await _own_message(session, auth, message_id)
    party_id = data.party_id
    contact_id = data.contact_id
    if data.accept_suggestion and msg.suggestion_party_id:
        party_id = msg.suggestion_party_id
    if party_id is not None:
        if not core_api.has_permission(auth, "parties.write"):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "Zuordnen braucht das Recht parties.write"
            )
        party = await core_api.get_party(session, party_id)
        if party is None:
            raise _unprocessable("Kunde nicht gefunden")
        if contact_id is not None and all(c.id != contact_id for c in party.contacts):
            raise _unprocessable("Ansprechpartner gehört nicht zu diesem Kunden")
    msg.party_id = party_id
    msg.contact_id = contact_id
    if party_id is not None:
        msg.suggestion_party_id = None
    await session.commit()
    return await get_message(message_id, request, session, auth)


@router.post("/messages/{message_id}/move", response_model=MessageDetail, dependencies=WRITE)
async def move(
    message_id: uuid.UUID,
    data: MoveIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> MessageDetail:
    msg = await _own_message(session, auth, message_id)
    account = await _own_account(session, auth)
    target = await session.get(MailboxFolder, data.mailbox_id)
    if target is None or account is None or target.account_id != account.id:
        raise _unprocessable("Zielordner nicht gefunden")
    try:
        await service.move_message(request.app.state.settings, session, msg, target)
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return await get_message(message_id, request, session, auth)


@router.post("/messages/{message_id}/spam", response_model=MessageDetail, dependencies=WRITE)
async def spam_message(
    message_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> MessageDetail:
    """Mail direkt aus der Liste als Spam markieren (in den Spam-Ordner verschieben)."""
    msg = await _own_message(session, auth, message_id)
    try:
        await service.mark_spam(request.app.state.settings, session, msg)
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return await get_message(message_id, request, session, auth)


@router.post("/messages/{message_id}/delete", dependencies=WRITE)
async def delete_mail(
    message_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> dict:
    msg = await _own_message(session, auth, message_id)
    try:
        await service.delete_message(request.app.state.settings, session, msg)
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return {"ok": True}


def _addresses(values: list[str], field: str, errors: list) -> list[str]:
    out: list[str] = []
    for i, raw in enumerate(values):
        try:
            addr = _EMAIL.validate_python(raw.strip())
        except ValidationError:
            errors.append((("body", field, i), f"Keine gültige E-Mail-Adresse: {raw}"))
            continue
        if addr.lower() not in (x.lower() for x in out):
            out.append(addr)
    return out


async def _own_draft(
    session: core_api.Session, auth: core_api.Auth, message_id: uuid.UUID
) -> IncomingMessage:
    msg = await _own_message(session, auth, message_id)
    box = await session.get(MailboxFolder, msg.mailbox_id) if msg.mailbox_id else None
    if box is None or box.role != "drafts":
        raise _unprocessable("Das ist kein Entwurf")
    return msg


async def _files(
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    data: ComposeIn,
    uploads: list[UploadFile],
    party_id: uuid.UUID | None,
    errors: list,
) -> list[tuple[str, str, bytes]]:
    """Anhänge aus der ursprünglichen Mail bzw. dem Entwurf, Belege des Kunden, eigene Dateien."""
    settings = request.app.state.settings
    limit = settings.mail_attachments_max_mb * 1024 * 1024
    out: list[tuple[str, str, bytes]] = []
    sources = [i for i in (data.original_id, data.draft_id) if i]
    for att_id in data.attachment_ids:
        att = await session.get(IncomingAttachment, att_id)
        if att is None or att.message_id not in sources:
            errors.append((("body", "files"), "Ein Anhang ist nicht mehr da"))
            continue
        _info, blob = await core_api.read_file(session, settings, att.file_id)
        out.append((att.filename, att.content_type, blob))
    if data.documents:
        docs = await core_api.party_documents(session, auth, party_id) if party_id else []
        by_ref = {(d.kind, d.id): d.file_id for d in docs if d.file_id}
        for ref in data.documents:
            file_id = by_ref.get((ref.kind, ref.id))
            if file_id is None:
                errors.append((("body", "files"), "Beleg nicht gefunden oder ohne PDF"))
                continue
            info, blob = await core_api.read_file(session, settings, file_id)
            out.append((info.filename, info.content_type, blob))
    total = sum(len(blob) for _, _, blob in out)
    for f in uploads:
        name = f.filename or "datei"
        if core_api.blocked_attachment(name):
            errors.append((("body", "files"), f"Dateityp nicht erlaubt: {name}"))
            continue
        blob = await f.read(max(limit - total, 0) + 1)
        total += len(blob)
        if total > limit:
            break
        out.append((name, f.content_type or "application/octet-stream", blob))
    if total > limit:
        errors.append(
            (
                ("body", "files"),
                f"Anhänge zusammen höchstens {settings.mail_attachments_max_mb} MB",
            )
        )
    return out


@router.post("/compose", response_model=ComposeOut, dependencies=WRITE)
async def compose(
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    data: Annotated[str, Form(description="ComposeIn als JSON")],
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 – FastAPI-Standard
) -> ComposeOut:
    """Mail senden oder als Entwurf speichern, aus dem Postfach des Benutzers."""
    try:
        mail_in = ComposeIn.model_validate_json(data)
    except ValidationError as exc:
        raise _unprocessable("Ungültige Angaben") from exc
    settings = request.app.state.settings
    account = await _own_account(session, auth)
    if account is None:
        raise _unprocessable("Noch kein Postfach eingerichtet (Mein Konto → E-Mail-Postfach)")
    original = (
        await _own_message(session, auth, mail_in.original_id) if mail_in.original_id else None
    )
    draft = await _own_draft(session, auth, mail_in.draft_id) if mail_in.draft_id else None

    party_id = mail_in.party_id or next((m.party_id for m in (original, draft) if m), None)
    if party_id and (
        await core_api.get_party(session, party_id) is None
        or await core_api.party_locked(session, party_id)
    ):
        party_id = None
    errors: list = []
    mail = service.Outgoing(
        to=_addresses(mail_in.to, "to", errors),
        cc=_addresses(mail_in.cc, "cc", errors),
        bcc=_addresses(mail_in.bcc, "bcc", errors),
        subject=" ".join(mail_in.subject.split()),
        body=mail_in.body,
    )
    sending = mail_in.action == "send"
    if sending:
        if not mail.to and not errors:
            errors.append((("body", "to"), "Bitte mindestens einen Empfänger eingeben"))
        if not mail.subject:
            errors.append((("body", "subject"), "Betreff fehlt"))
        if not mail.body.strip():
            errors.append((("body", "body"), "Text fehlt"))
    mail.files = await _files(request, session, auth, mail_in, files, party_id, errors)
    core_api.raise_errors(errors)

    if original is not None and mail_in.kind == "reply":
        mail.in_reply_to = original.message_id_header
        mail.references = " ".join(
            x for x in (original.references_header, original.message_id_header) if x
        )
    elif draft is not None:
        mail.in_reply_to, mail.references = draft.in_reply_to, draft.references_header

    try:
        if sending:
            raw = await service.send_mail(settings, session, account, mail)
        else:
            saved = await service.create_draft(settings, session, account, mail)
    except MailboxError as exc:
        raise _unprocessable(str(exc)) from exc
    saved_id: uuid.UUID | None = None
    try:
        if sending:
            saved = await service.record_sent(settings, session, account, raw, mail.bcc)
            if mail.in_reply_to:
                await service.mark_answered(settings, session, account, mail.in_reply_to)
        if party_id and saved.party_id is None:
            saved.party_id, saved.suggestion_party_id = party_id, None
        saved_id = saved.id
        await session.commit()
    except Exception:
        if not sending:
            raise
        # Die Mail ist draußen: Ein Fehler beim Nachtragen darf nicht wie ein gescheiterter
        # Versand aussehen, sonst geht sie doppelt hinaus
        saved_id = None
        await session.rollback()
        log.exception("Mail gesendet, aber nicht im Spiegel vermerkt")
    if mail_in.draft_id is not None:
        try:
            old = await _own_draft(session, auth, mail_in.draft_id)
            await service.destroy_draft(settings, session, old)
            await session.commit()
        except MailboxError as exc:
            await session.rollback()
            log.warning("Alter Entwurf blieb im Postfach: %s", exc)
    return ComposeOut(id=saved_id)


# ---------- Unterhaltung und Belege ----------


@router.get("/messages/{message_id}/thread", response_model=list[ThreadItem], dependencies=READ)
async def get_thread(
    message_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> list[ThreadItem]:
    """Die Unterhaltung zu einer Mail, älteste zuerst."""
    msg = await _own_message(session, auth, message_id)
    account = await _own_account(session, auth)
    assert account is not None
    own, sent = await service.thread(session, account, msg)
    if not core_api.has_permission(auth, "parties.read"):
        sent = []
    items = [
        ThreadItem(
            id=m.id,
            at=m.received_at or m.created_at,
            direction="out" if service.is_own(account, m) else "in",
            who=", ".join(m.to_addrs)
            if service.is_own(account, m)
            else m.sender_name or m.sender_addr or "unbekannt",
            subject=m.subject or "(ohne Betreff)",
            text=(m.body_text or "")[:20000],
            path=f"/posteingang/{m.id}",
            current=m.id == msg.id,
        )
        for m in own
    ] + [
        ThreadItem(
            id=m.id,
            at=m.at,
            direction="out",
            who=", ".join(m.to_addrs),
            subject=m.subject,
            text=m.body_text[:20000],
        )
        for m in sent
    ]
    return sorted(items, key=lambda i: i.at)


@router.get("/messages/{message_id}/links", response_model=list[LinkOut], dependencies=READ)
async def message_links(
    message_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> list[LinkOut]:
    """Belege, an denen diese Mail abgelegt ist (nur mit Leserecht)."""
    msg = await _own_message(session, auth, message_id)
    links = await session.scalars(select(MessageLink).where(MessageLink.message_id == msg.id))
    docs = await core_api.flow_docs(session, auth, [(x.kind, x.doc_id) for x in links])
    return [
        LinkOut(
            kind=d.kind,
            id=d.id,
            label=d.label,
            number=d.number,
            subtitle=d.subtitle,
            path=d.path,
            status=d.status,
        )
        for d in docs
    ]


@router.put("/messages/{message_id}/links", response_model=list[LinkOut], dependencies=WRITE)
async def add_link(
    message_id: uuid.UUID, data: DocRef, session: core_api.Session, auth: core_api.Auth
) -> list[LinkOut]:
    """Mail an einem Beleg des zugeordneten Kunden ablegen."""
    msg = await _own_message(session, auth, message_id)
    if msg.party_id is None:
        raise _unprocessable("Bitte die Mail zuerst einem Kunden zuordnen")
    docs = await core_api.party_documents(session, auth, msg.party_id)
    if not any(d.kind == data.kind and d.id == data.id for d in docs):
        raise _unprocessable("Der Beleg gehört nicht zu diesem Kunden")
    await session.execute(
        insert(MessageLink)
        .values(
            id=uuid.uuid4(),
            tenant_id=auth.tenant_id,
            message_id=msg.id,
            kind=data.kind,
            doc_id=data.id,
        )
        .on_conflict_do_nothing()
    )
    await session.commit()
    return await message_links(message_id, session, auth)


@router.delete(
    "/messages/{message_id}/links/{kind}/{doc_id}",
    response_model=list[LinkOut],
    dependencies=WRITE,
)
async def remove_link(
    message_id: uuid.UUID,
    kind: str,
    doc_id: uuid.UUID,
    session: core_api.Session,
    auth: core_api.Auth,
) -> list[LinkOut]:
    msg = await _own_message(session, auth, message_id)
    await session.execute(
        delete(MessageLink).where(
            MessageLink.message_id == msg.id, MessageLink.kind == kind, MessageLink.doc_id == doc_id
        )
    )
    await session.commit()
    return await message_links(message_id, session, auth)


@router.get("/linked/{kind}/{doc_id}", response_model=list[MessageItem], dependencies=READ)
async def linked_messages(
    kind: str, doc_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> list[MessageItem]:
    """Eigene Mails an einem Beleg, neueste zuerst, ohne Entwürfe und Papierkorb."""
    account = await _own_account(session, auth)
    if account is None or not await core_api.flow_docs(session, auth, [(kind, doc_id)]):
        return []
    rows = (
        await session.execute(
            select(IncomingMessage, MailboxFolder.name, MailboxFolder.role)
            .join(MessageLink, MessageLink.message_id == IncomingMessage.id)
            .outerjoin(MailboxFolder, MailboxFolder.id == IncomingMessage.mailbox_id)
            .where(
                IncomingMessage.account_id == account.id,
                MessageLink.kind == kind,
                MessageLink.doc_id == doc_id,
                func.coalesce(MailboxFolder.role, "").not_in(("drafts", "trash")),
            )
            .order_by(IncomingMessage.received_at.desc().nulls_last())
            .limit(200)
        )
    ).all()
    counts = await service.attachment_counts(session, [m.id for m, _, _ in rows])
    return [await _item(session, m, name, counts, {}, box_role=role) for m, name, role in rows]
