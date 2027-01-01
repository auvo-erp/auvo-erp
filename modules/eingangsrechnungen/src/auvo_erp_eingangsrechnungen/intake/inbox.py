"""Rechnungen aus Mails im persönlichen Posteingang übernehmen (seit 0.77).

Das Modul Posteingang ist optional: Ohne es gibt es die Karte an der Mail nicht. Gelesen wird
immer nur das Postfach des angemeldeten Benutzers.
"""

import asyncio
import uuid

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import public as purchases
from ..models import PurchaseInvoice
from . import service
from .api import READ, WRITE, ImportOut, _commit, _full, _may_draft
from .mailbox import MailFile, group_files, invoice_kind

router = APIRouter(
    prefix="/import/inbox",
    tags=["Rechnungsimport"],
    dependencies=[core_api.require("posteingang.read")],
)


class InboxFile(BaseModel):
    """Ein möglicher Beleg der Mail."""

    attachment_id: uuid.UUID
    filename: str
    also: list[str] = []  # weitere Dateien desselben Belegs, z. B. das PDF zur XRechnung
    entry: ImportOut | None = None  # schon eingelesen
    # hängt ohne Import an einem Beleg, z. B. von Hand erfasst
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = None


class InboxIn(BaseModel):
    attachment_id: uuid.UUID


async def _mail(session, auth: core_api.Auth, message_id: uuid.UUID):
    if await core_api.module_active(session, "posteingang"):
        from auvo_erp_posteingang.public import get_mail

        mail = await get_mail(session, auth.user_id, message_id)
        if mail is not None:
            return mail
    raise HTTPException(404, "Mail nicht gefunden")


async def _groups(session, settings, mail) -> list[tuple]:
    """Belege der Mail als (Anhang, weitere Anhänge). Nur mit XML dabei müssen die Dateien
    gelesen werden, sonst ist jedes PDF ein Beleg."""
    if not mail.received:
        return []
    files = [
        f
        for f in mail.files
        if f.filename.lower().endswith((".pdf", ".xml"))
        or f.content_type in ("application/pdf", "application/xml", "text/xml")
    ]
    xml = any(f.filename.lower().endswith(".xml") or f.content_type.endswith("xml") for f in files)
    if not xml:
        return [(f, []) for f in files]
    by_file: dict[int, object] = {}
    readable = []
    for f in files:
        _info, data = await core_api.read_file(session, settings, f.file_id)
        kind = await asyncio.to_thread(invoice_kind, data)
        if kind:
            item = MailFile(f.filename, data, kind)
            by_file[id(item)] = f
            readable.append(item)
    groups = await asyncio.to_thread(group_files, readable)
    return [(by_file[id(main)], [by_file[id(x)] for x in extra]) for main, extra in groups]


async def _state(session, auth, main, extra) -> InboxFile:
    out = InboxFile(attachment_id=main.id, filename=main.filename, also=[x.filename for x in extra])
    imp = await service.by_sha(session, main.sha256)
    if imp is not None:
        out.entry = await _full(session, imp, auth)
    elif (inv := await purchases.invoice_by_file(session, main.sha256)) is not None:
        out.invoice_id, out.invoice_number = inv.id, inv.number
    return out


@router.get("/{message_id}", response_model=list[InboxFile], dependencies=READ)
async def inbox_files(
    message_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> list[InboxFile]:
    """Mögliche Rechnungen einer eigenen Mail und was aus ihnen wurde."""
    mail = await _mail(session, auth, message_id)
    groups = await _groups(session, request.app.state.settings, mail)
    return [await _state(session, auth, main, extra) for main, extra in groups]


@router.post("/{message_id}", response_model=list[InboxFile], dependencies=WRITE)
async def take_over(
    message_id: uuid.UUID,
    data: InboxIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> list[InboxFile]:
    """Einen Anhang (mit seinen weiteren Dateien) einlesen und als Entwurf anlegen."""
    _may_draft(auth)
    settings = request.app.state.settings
    mail = await _mail(session, auth, message_id)
    groups = await _groups(session, settings, mail)
    group = next((g for g in groups if g[0].id == data.attachment_id), None)
    if group is None:
        raise HTTPException(404, "Anhang nicht gefunden")
    main, extra = group

    async def read(f) -> bytes:
        return (await core_api.read_file(session, settings, f.file_id))[1]

    try:
        async with session.begin_nested():
            imp = await service.add_import(
                session,
                settings,
                filename=main.filename,
                data=await read(main),
                source="inbox",
                user_id=auth.user_id,
                mail={
                    "from": mail.sender,
                    "subject": mail.subject,
                    "received_at": mail.received_at,
                    "inbox_id": mail.id,
                },
                attachments=[(x.filename, await read(x)) for x in extra],
            )
    except service.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except service.Invalid as exc:
        raise HTTPException(422, str(exc)) from exc
    await service.process(session, settings, imp, user_id=auth.user_id)
    invoice = await session.get(PurchaseInvoice, imp.invoice_id) if imp.invoice_id else None
    await _commit(session)

    if core_api.has_permission(auth, "posteingang.write"):
        from auvo_erp_posteingang.public import mark_done

        may_assign = core_api.has_permission(auth, "parties.write")
        await mark_done(
            session,
            settings,
            auth.user_id,
            mail.id,
            party_id=invoice.party_id if invoice and may_assign else None,
        )
        await _commit(session)
    return [await _state(session, auth, m, x) for m, x in groups]
