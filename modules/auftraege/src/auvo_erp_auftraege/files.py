"""Dateien am Auftrag (seit 0.83): Vorlagen, Freigaben, Fotos – hochgeladen oder aus einer Mail.

Anders als die Belege (`auftraege_documents`) dürfen sie jederzeit dazu und wieder weg, auch bei
erledigten Aufträgen (z. B. Fotos vom Ergebnis). Große Originale bleiben auf dem Netzlaufwerk;
dafür gibt es am Auftrag das Feld `folder`.
"""

import hashlib
import uuid
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .models import Order, OrderFile
from .schemas import FileOut, FilePatch, InboxFile, InboxIn, InboxOrder, InboxOut

ENTITY = "auftraege.order"
READ = [core_api.require("auftraege.read")]
WRITE = [core_api.require("auftraege.write")]
INBOX = [core_api.require("posteingang.read")]
MAX_MB = 25
MAX_FILES = 200
FileKind = Literal["print", "approval", "photo", "other"]

router = APIRouter(tags=["Aufträge"])


def _type(data: bytes) -> str:
    """Art nach dem Inhalt, nicht nach der Angabe des Browsers (sie steuert die Vorschau)."""
    if data[:5] == b"%PDF-":
        return "application/pdf"
    return core_api.image_type(data) or "application/octet-stream"


async def _order(session, order_id: uuid.UUID) -> Order:
    order = await session.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return order


async def _file(session, file_id: uuid.UUID) -> OrderFile:
    row = await session.get(OrderFile, file_id)
    if row is None:
        raise HTTPException(404, "Datei nicht gefunden")
    return row


async def files_of(session, order_id: uuid.UUID) -> list[OrderFile]:
    return list(
        await session.scalars(
            select(OrderFile)
            .where(OrderFile.order_id == order_id)
            .order_by(OrderFile.created_at.desc(), OrderFile.id)
        )
    )


async def remove_all(session, order_id: uuid.UUID) -> None:
    """Alle Dateien eines Auftrags samt Inhalt entfernen, bevor er selbst gelöscht wird."""
    from . import shipping
    from .approvals import forget_links

    await forget_links(session, [order_id])
    await shipping.remove_all(session, order_id)
    for row in await files_of(session, order_id):
        await _delete(session, row)


async def _check_free(session, row: OrderFile) -> None:
    """Freigegebene Dateien bleiben als Nachweis, solange es den Auftrag gibt."""
    from .approvals import blocking_version

    found = await blocking_version(session, row)
    if found is None:
        return
    version, status = found
    if status == "approved":
        raise HTTPException(409, f"Vom Kunden freigegeben (Fassung {version}), bleibt am Auftrag")
    raise HTTPException(
        409, f"Liegt beim Kunden zur Freigabe (Fassung {version}). Erst die Freigabe zurückziehen"
    )


async def _delete(session, row: OrderFile) -> None:
    stored = row.file_id
    await session.delete(row)
    await session.flush()
    await core_api.delete_file(session, stored)


async def _add(
    session,
    settings,
    order: Order,
    *,
    filename: str,
    data: bytes,
    kind: str,
    note: str | None,
    user_id: uuid.UUID,
) -> OrderFile:
    if not data:
        core_api.raise_errors([(("body", "file"), "Die Datei ist leer")])
    if len(data) > MAX_MB * 1024 * 1024:
        core_api.raise_errors([(("body", "file"), f"Datei höchstens {MAX_MB} MB")])
    present = await files_of(session, order.id)
    if len(present) >= MAX_FILES:
        core_api.raise_errors([(("body", "file"), f"Höchstens {MAX_FILES} Dateien je Auftrag")])
    sha = hashlib.sha256(data).hexdigest()
    same = next((f for f in present if f.sha256 == sha), None)
    if same is not None:
        raise HTTPException(409, f"Diese Datei hängt schon am Auftrag ({same.filename})")
    content_type = _type(data)
    stored = await core_api.save_file(
        session,
        settings,
        filename=filename,
        data=data,
        content_type=content_type,
        created_by=user_id,
    )
    row = OrderFile(
        order_id=order.id,
        file_id=stored.id,
        kind=kind,
        filename=stored.filename,
        content_type=content_type,
        size=len(data),
        sha256=sha,
        note=note,
        created_by=user_id,
    )
    session.add(row)
    _record(session, order, "added", f"Datei „{stored.filename}“ hinzugefügt")
    try:
        await session.commit()
    except IntegrityError as exc:  # gleichzeitig zweimal hochgeladen oder Auftrag gelöscht
        await session.rollback()
        raise HTTPException(409, "Die Datei ließ sich nicht speichern, bitte neu laden") from exc
    await session.refresh(row)
    return row


def _record(session, order: Order, what: str, text: str) -> None:
    core_api.record_event(
        session,
        action=f"auftraege.file.{what}",
        summary=f"Auftrag {order.number or 'Entwurf'}: {text}",
        entity_type=ENTITY,
        entity_id=order.id,
    )


@router.get("/orders/{order_id}/files", response_model=list[FileOut], dependencies=READ)
async def list_files(order_id: uuid.UUID, session: core_api.Session) -> list[OrderFile]:
    await _order(session, order_id)
    return await files_of(session, order_id)


@router.post(
    "/orders/{order_id}/files", response_model=FileOut, status_code=201, dependencies=WRITE
)
async def upload_file(
    order_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    file: Annotated[UploadFile, File()],
    kind: Annotated[FileKind, Form()] = "other",
) -> OrderFile:
    order = await _order(session, order_id)
    return await _add(
        session,
        request.app.state.settings,
        order,
        filename=file.filename or "datei",
        data=await file.read(MAX_MB * 1024 * 1024 + 1),
        kind=kind,
        note=None,
        user_id=auth.user_id,
    )


@router.patch("/files/{file_id}", response_model=FileOut, dependencies=WRITE)
async def update_file(file_id: uuid.UUID, data: FilePatch, session: core_api.Session) -> OrderFile:
    row = await _file(session, file_id)
    changes = data.model_dump(exclude_unset=True)
    if "kind" in changes and changes["kind"] is None:
        core_api.raise_errors([(("body", "kind"), "Darf nicht leer sein")])
    for key, value in changes.items():
        setattr(row, key, value)
    await session.commit()
    return row


@router.delete("/files/{file_id}", status_code=204, dependencies=WRITE)
async def delete_file(file_id: uuid.UUID, session: core_api.Session) -> None:
    row = await _file(session, file_id)
    # sperrt den Auftrag: Eine Freigabe kann nicht gleichzeitig hinausgehen
    await session.execute(select(Order.id).where(Order.id == row.order_id).with_for_update())
    await _check_free(session, row)
    _record(
        session, await _order(session, row.order_id), "removed", f"Datei „{row.filename}“ gelöscht"
    )
    await _delete(session, row)
    await session.commit()


@router.get("/files/{file_id}/content", dependencies=READ)
async def file_content(file_id: uuid.UUID, request: Request, session: core_api.Session) -> Response:
    """Inhalt als Download (die Vorschau zeigt die Oberfläche über eine Objekt-URL an)."""
    row = await _file(session, file_id)
    _, data = await core_api.read_file(session, request.app.state.settings, row.file_id)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(row.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


# ---------- Aus dem Posteingang (optional) ----------


async def _mail(session, auth: core_api.Auth, message_id: uuid.UUID):
    if await core_api.module_active(session, "posteingang"):
        from auvo_erp_posteingang.public import get_mail

        mail = await get_mail(session, auth.user_id, message_id)
        if mail is not None:
            return mail
    raise HTTPException(404, "Mail nicht gefunden")


async def _inbox(session, mail) -> InboxOut:
    # Bilder im Text (Logos in Signaturen) sind keine Vorlagen
    files = [f for f in mail.files if not f.is_inline]
    if mail.party_id is None or not files:
        return InboxOut(files=[], orders=[])
    orders = list(
        await session.scalars(
            select(Order)
            .where(Order.party_id == mail.party_id, Order.status != "cancelled")
            .order_by(Order.order_date.desc(), Order.created_at.desc())
            .limit(50)
        )
    )
    taken = (
        await session.execute(
            select(OrderFile.sha256, OrderFile.order_id).where(
                OrderFile.sha256.in_([f.sha256 for f in files]),
                OrderFile.order_id.in_([o.id for o in orders]),
            )
        )
    ).all()
    return InboxOut(
        files=[
            InboxFile(
                attachment_id=f.id,
                filename=f.filename,
                size=f.size,
                order_ids=[order_id for sha, order_id in taken if sha == f.sha256],
            )
            for f in files
        ],
        orders=[InboxOrder.model_validate(o) for o in orders],
    )


@router.get("/inbox/{message_id}", response_model=InboxOut, dependencies=[*READ, *INBOX])
async def inbox_files(
    message_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> InboxOut:
    """Anhänge einer eigenen Mail und die Aufträge ihres Kunden."""
    return await _inbox(session, await _mail(session, auth, message_id))


@router.post("/inbox/{message_id}", response_model=InboxOut, dependencies=[*WRITE, *INBOX])
async def take_attachment(
    message_id: uuid.UUID,
    data: InboxIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> InboxOut:
    """Anhang als Datei an einen Auftrag des Kunden hängen (als Kopie, die Mail bleibt)."""
    settings = request.app.state.settings
    mail = await _mail(session, auth, message_id)
    attachment = next((f for f in mail.files if f.id == data.attachment_id), None)
    if attachment is None:
        raise HTTPException(404, "Anhang nicht gefunden")
    order = await _order(session, data.order_id)
    if mail.party_id is None or order.party_id != mail.party_id:
        raise HTTPException(409, "Der Auftrag gehört nicht zum Kunden dieser Mail")
    _, content = await core_api.read_file(session, settings, attachment.file_id)
    await _add(
        session,
        settings,
        order,
        filename=attachment.filename,
        data=content,
        kind=data.kind,
        note=None,
        user_id=auth.user_id,
    )
    return await _inbox(session, mail)
