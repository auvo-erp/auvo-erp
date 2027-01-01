"""REST-API des Rechnungsimports: /api/eingangsrechnungen/import/…"""

import hashlib
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError

from ..models import PurchaseInvoice
from ..settings import PurchaseSettings
from . import service
from .extract import FORMATS
from .models import PurchaseImport

READ = [core_api.require("eingangsrechnungen.import.read")]
WRITE = [core_api.require("eingangsrechnungen.import.write")]
MAX_FILES = 50

router = APIRouter(prefix="/import", tags=["Rechnungsimport"])

Status = Literal["pending", "imported", "duplicate", "unrecognized", "error"]
# „Zu prüfen“: alles, bei dem noch etwas zu tun ist (Standard der Liste), dazu Übernommene,
# deren Beleg noch ein Entwurf ist (prüfen und buchen)
OPEN = ("pending", "duplicate", "unrecognized", "error")
# booked: übernommen und der Beleg gebucht (auch bezahlt)
Filter = Literal["open", "booked", "pending", "imported", "duplicate", "unrecognized", "error"]


class ImportOut(BaseModel):
    id: uuid.UUID
    source: str
    mail_from: str | None
    mail_subject: str | None
    mail_path: str | None = None  # Mail im eigenen Posteingang
    received_at: datetime | None
    filename: str
    size: int
    has_file: bool
    attachments: list[str]
    format: str | None
    format_label: str | None
    status: str
    duplicate_reason: str | None
    message: str | None
    supplier_name: str | None
    invoice_number: str | None
    total_gross: Decimal | None
    invoice_id: uuid.UUID | None
    # Stand des Belegs in den Eingangsrechnungen: draft (Entwurf), booked (gebucht, auch bezahlt),
    # cancelled (storniert), deleted (Entwurf gelöscht); None ohne Beleg
    invoice_state: Literal["draft", "booked", "cancelled", "deleted"] | None
    # interne Belegnummer, sobald gebucht
    invoice_doc_number: str | None
    created_at: datetime
    # Übernahme trotz Dublette bzw. als leerer Entwurf möglich
    can_accept: bool


class ImportList(BaseModel):
    items: list[ImportOut]
    total: int
    counts: dict[str, int]


class UploadError(BaseModel):
    filename: str
    message: str


class UploadResult(BaseModel):
    items: list[ImportOut]
    errors: list[UploadError]


class MailboxOut(BaseModel):
    enabled: bool
    host: str | None
    started_at: datetime | None
    finished_at: datetime | None
    result: int | None
    error: str | None
    last_success_at: datetime | None


def _out(
    imp: PurchaseImport, invoice_state: str | None = None, doc_number: str | None = None
) -> ImportOut:
    return ImportOut(
        id=imp.id,
        source=imp.source,
        mail_from=imp.mail_from,
        mail_subject=imp.mail_subject,
        received_at=imp.received_at,
        filename=imp.filename,
        size=imp.size,
        has_file=imp.file_id is not None,
        attachments=[a["filename"] for a in imp.attachments or []],
        format=imp.format,
        format_label=FORMATS.get(imp.format or "", None),
        status=imp.status,
        duplicate_reason=imp.duplicate_reason,
        message=imp.message,
        supplier_name=imp.supplier_name,
        invoice_number=imp.invoice_number,
        total_gross=imp.total_gross,
        invoice_id=imp.invoice_id,
        invoice_state=invoice_state,  # type: ignore[arg-type]
        invoice_doc_number=doc_number,
        created_at=imp.created_at,
        can_accept=imp.file_id is not None
        and (
            imp.status in ("unrecognized", "error")
            or (imp.status == "duplicate" and imp.duplicate_reason == "number")
        ),
    )


def _may_draft(auth: core_api.Auth) -> None:
    """Entwürfe in den Eingangsrechnungen anlegen braucht deren Schreibrecht."""
    if not core_api.has_permission(auth, "eingangsrechnungen.write"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Keine Berechtigung: Eingangsrechnungen erfassen (eingangsrechnungen.write)",
        )


async def _full(session, imp: PurchaseImport, auth: core_api.Auth) -> ImportOut:
    out = _out(imp, *await service.invoice_link(session, imp))
    if imp.inbox_message_id and imp.created_by == auth.user_id:  # fremde Mails öffnet niemand
        out.mail_path = f"/posteingang/{imp.inbox_message_id}"
    return out


async def _load(session, import_id: uuid.UUID) -> PurchaseImport:
    imp = await session.get(PurchaseImport, import_id)
    if imp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Import nicht gefunden")
    return imp


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Datenkonflikt beim Speichern") from exc


@router.get("/imports", response_model=ImportList, dependencies=READ)
async def list_imports(
    session: core_api.Session,
    auth: core_api.Auth,
    status_: Annotated[Filter | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ImportList:
    stmt = select(PurchaseImport)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                PurchaseImport.filename.ilike(like),
                PurchaseImport.supplier_name.ilike(like),
                PurchaseImport.invoice_number.ilike(like),
                PurchaseImport.mail_from.ilike(like),
                PurchaseImport.mail_subject.ilike(like),
            )
        )
    counts = dict(
        (
            await session.execute(
                stmt.with_only_columns(PurchaseImport.status, func.count()).group_by(
                    PurchaseImport.status
                )
            )
        ).all()
    )

    def with_invoice(*statuses: str):
        return and_(
            PurchaseImport.status == "imported",
            exists().where(
                PurchaseInvoice.id == PurchaseImport.invoice_id,
                PurchaseInvoice.status.in_(statuses),
            ),
        )

    filters = {
        "open": or_(PurchaseImport.status.in_(OPEN), with_invoice("draft")),
        "booked": with_invoice("open", "partial", "paid"),
    }
    for key, cond in filters.items():
        counts[key] = (
            await session.scalar(select(func.count()).select_from(stmt.where(cond).subquery())) or 0
        )
    if status_ in filters:
        stmt = stmt.where(filters[status_])
    elif status_:
        stmt = stmt.where(PurchaseImport.status == status_)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = await session.scalars(
        stmt.order_by(PurchaseImport.created_at.desc(), PurchaseImport.id)
        .limit(limit)
        .offset(offset)
    )
    return ImportList(
        items=[await _full(session, r, auth) for r in rows], total=total, counts=counts
    )


@router.post("/imports", response_model=UploadResult, status_code=201, dependencies=WRITE)
async def upload(
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    files: Annotated[list[UploadFile], File()],
) -> UploadResult:
    """PDF- und XML-Dateien einlesen (je höchstens 20 MB, bis zu 50 auf einmal). Jede Datei wird
    sofort ausgewertet; was nicht passt, steht in `errors`."""
    _may_draft(auth)
    if len(files) > MAX_FILES:
        core_api.raise_errors([(("body", "files"), f"Höchstens {MAX_FILES} Dateien auf einmal")])
    settings = request.app.state.settings
    items, errors = [], []
    for f in files:
        name = f.filename or "rechnung"
        data = await f.read(service.MAX_FILE_SIZE + 1)
        try:
            async with session.begin_nested():
                imp = await service.add_import(
                    session, settings, filename=name, data=data, user_id=auth.user_id
                )
        except (service.Invalid, service.Conflict) as exc:
            errors.append(UploadError(filename=name, message=str(exc)))
            continue
        await service.process(session, settings, imp, user_id=auth.user_id)
        await _commit(session)
        items.append(await _full(session, imp, auth))
    return UploadResult(items=items, errors=errors)


@router.get("/imports/{import_id}", response_model=ImportOut, dependencies=READ)
async def get_import(
    import_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> ImportOut:
    return await _full(session, await _load(session, import_id), auth)


@router.post("/imports/{import_id}/accept", response_model=ImportOut, dependencies=WRITE)
async def accept(
    import_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> ImportOut:
    """Trotz gleicher Rechnungsnummer bzw. ohne erkannte Rechnung als Entwurf übernehmen."""
    _may_draft(auth)
    imp = await _load(session, import_id)
    if not _out(imp).can_accept:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Dieser Import lässt sich nicht übernehmen"
            + (
                " (die Datei gehört schon zu einem Beleg)" if imp.duplicate_reason == "file" else ""
            ),
        )
    await service.process(
        session, request.app.state.settings, imp, force=True, user_id=auth.user_id
    )
    await _commit(session)
    return await _full(session, imp, auth)


@router.post("/imports/{import_id}/retry", response_model=ImportOut, dependencies=WRITE)
async def retry(
    import_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> ImportOut:
    """Erneut auswerten, z. B. nachdem der Lieferant angelegt oder ein Beleg storniert wurde."""
    _may_draft(auth)
    imp = await _load(session, import_id)
    if imp.status == "imported":
        raise HTTPException(status.HTTP_409_CONFLICT, "Schon übernommen")
    await service.process(session, request.app.state.settings, imp, user_id=auth.user_id)
    await _commit(session)
    return await _full(session, imp, auth)


@router.delete("/imports/{import_id}", status_code=204, dependencies=WRITE)
async def delete_import(import_id: uuid.UUID, session: core_api.Session) -> Response:
    """Eintrag mit seinen Dateien entfernen (ein übernommener Beleg bleibt unberührt)."""
    imp = await _load(session, import_id)
    await service.remove(session, imp)
    await _commit(session)
    return Response(status_code=204)


@router.get("/imports/{import_id}/file", dependencies=READ)
async def download(import_id: uuid.UUID, request: Request, session: core_api.Session) -> Response:
    imp = await _load(session, import_id)
    if imp.file_id is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Die Datei liegt nur noch am Beleg in den Eingangsrechnungen"
        )
    _meta, data = await core_api.read_file(session, request.app.state.settings, imp.file_id)
    if hashlib.sha256(data).hexdigest() != imp.sha256:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Prüfsumme der Datei stimmt nicht; bitte die Verwaltung informieren",
        )
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(imp.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/mailbox", response_model=MailboxOut, dependencies=READ)
async def mailbox_status(request: Request, session: core_api.Session) -> MailboxOut:
    """Stand des Postfachs: eingeschaltet, letzter Lauf, Fehler."""
    conf = await core_api.module_settings(session, request.app.state.settings, PurchaseSettings)
    job = await core_api.job_status(session, "eingangsrechnungen.postfach")
    return MailboxOut(
        enabled=conf.import_fetch_enabled,
        host=conf.import_imap_host,
        started_at=job.started_at if job else None,
        finished_at=job.finished_at if job else None,
        result=job.result if job else None,
        error=job.error if job else None,
        last_success_at=job.last_success_at if job else None,
    )
