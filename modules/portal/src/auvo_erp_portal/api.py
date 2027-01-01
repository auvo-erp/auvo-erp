"""Öffentliche Routen des Portals: /api/portal/… im Prozess `auvo_erp.portal`.

`open` tauscht das Token gegen ein Cookie, das nur für diesen einen Vorgang gilt (eigener Name
und Pfad). So bleiben mehrere offene Vorgänge nebeneinander nutzbar, und das Token steht in keiner
Adresse. Jede Anfrage prüft den Link neu: Zurückgezogen oder abgelaufen wirkt sofort.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import AfterValidator, BaseModel, EmailStr, StringConstraints

from . import MODULE_ID, accounts, links, withdrawals
from .models import PortalLink
from .public import (
    DOCUMENT_LABEL,
    KINDS,
    SHOWABLE,
    PortalHandler,
    PortalItem,
    consumer_gaps,
    legal_documents,
)
from .settings import PortalSettings

INVALID = "Dieser Link ist ungültig oder abgelaufen. Bitte melden Sie sich bei uns."
NOT_READY = "Online ist die Annahme gerade nicht möglich. Bitte melden Sie sich bei uns."
# Zu erraten ist ein Token nicht; die Drossel hält nur sinnlose Anfragen von der Datenbank fern
FAILURES = core_api.Throttle(limit=30, window_seconds=600)

# Der Widerruf verschickt eine Mail an eine frei eingegebene Adresse
WITHDRAWALS = core_api.Throttle(limit=10, window_seconds=3600)
TOO_MANY = "Zu viele Anfragen. Bitte senden Sie uns Ihren Widerruf per E-Mail."

router = APIRouter(tags=["Kundenportal"])

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class OpenIn(BaseModel):
    token: str


class AnswerIn(BaseModel):
    action: str
    name: Name
    comment: Comment | None = None
    checks: list[str] = []
    documents: list[uuid.UUID] | None = None  # Rechtstexte, die der Kunde vor sich hatte


def _no_links(value: str) -> str:
    # Die Angaben gehen als Bestätigung an die genannte Adresse: nicht für Werbung missbrauchbar
    if "://" in value or "www." in value.lower():
        raise ValueError("Bitte ohne Internetadressen")
    return value


class WithdrawIn(BaseModel):
    token: str | None = None  # aus dem Link des Vorgangs, sonst allgemeines Formular
    name: Annotated[Name, AfterValidator(_no_links)]
    contract: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=200),
        AfterValidator(_no_links),
    ]
    scope: Annotated[
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)],
        AfterValidator(_no_links),
    ] = ""
    email: EmailStr


class WithdrawOut(BaseModel):
    received_at: datetime
    name: str
    contract: str
    scope: str | None
    email: str
    mailed: bool


class Info(BaseModel):
    company: str
    phone: str | None
    email: str | None
    imprint_url: str | None
    privacy_url: str | None
    withdrawal: bool  # „Vertrag widerrufen“ anbieten
    login: bool  # Anmeldung für die Übersicht anbieten


class FileView(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size: int


class ActionView(BaseModel):
    key: str
    label: str
    primary: bool
    comment: Literal["optional", "required"]
    open_label: str | None
    summary: bool
    checks: list[tuple[str, str]]


class LineView(BaseModel):
    title: str
    text: str | None
    quantity: str
    total: str
    note: str | None


class ShippingView(BaseModel):
    text: str
    number: str | None
    url: str | None


class DocumentView(FileView):
    kind: str
    label: str


class ResultView(BaseModel):
    label: str
    good: bool
    name: str
    at: datetime
    comment: str | None


class View(Info):
    base: str
    title: str
    reference: str
    message: str | None
    files: list[FileView]
    files_as_list: bool
    actions: list[ActionView]
    result: ResultView | None
    notice: str | None
    lines: list[LineView]
    total: str | None
    total_note: str | None
    hints: list[str]
    documents: list[DocumentView]
    order_info: str | None
    contract: str | None  # widerrufbarer Vertrag
    shipping: list[ShippingView]


def _cookie(link_id: uuid.UUID) -> str:
    return f"auvo_portal_{link_id.hex}"


def _invalid() -> HTTPException:
    return HTTPException(404, INVALID)


@asynccontextmanager
async def _access(request: Request, token: str | None) -> AsyncIterator[tuple]:
    """Sitzung, Link und Handler zu einem Token, sonst immer dieselbe Meldung."""
    ip = request.client.host if request.client else "?"
    if FAILURES.blocked(ip):
        raise HTTPException(429, "Zu viele Versuche. Bitte später noch einmal öffnen.")
    tenant_id = links.tenant_of(token or "")
    if token is None or tenant_id is None:
        FAILURES.hit(ip)
        raise _invalid()
    try:
        async with core_api.portal_session(request, tenant_id, MODULE_ID) as session:
            link = await links.find(session, token)
            handler = KINDS.get(link.kind) if link else None
            if link is None or handler is None:
                raise LookupError
            # „auftraege.approval“ nur, solange das Modul „auftraege“ aktiv ist
            if not await core_api.module_active(session, link.kind.split(".")[0]):
                raise LookupError
            yield session, link, handler
    except LookupError as exc:
        if type(exc) is not LookupError:  # KeyError u. a. sind Programmfehler, nicht verstecken
            raise
        FAILURES.hit(ip)
        raise _invalid() from exc


@dataclass(frozen=True)
class Ref:
    """Geöffneter Vorgang, über einen Link oder aus der Übersicht."""

    kind: str
    target_id: uuid.UUID
    handler: PortalHandler
    base: str  # Adresse der Routen für Dateien und Antwort
    email: str | None = None  # Adresse eines angemeldeten Kunden


def _link_ref(link: PortalLink, handler: PortalHandler) -> Ref:
    return Ref(link.kind, link.target_id, handler, f"/api/portal/links/{link.id}")


async def _load(session, settings, ref: Ref) -> PortalItem:
    item = await ref.handler.load(session, ref.target_id)
    if item is None:
        raise LookupError
    # Bestellen dürfen Verbraucher nur, solange alle Pflichtangaben hinterlegt sind
    if any(a.summary for a in item.actions) and await consumer_gaps(session, settings):
        return replace(item, actions=[a for a in item.actions if not a.summary], notice=NOT_READY)
    return item


async def info_of(session, conf: PortalSettings) -> Info:
    company = await core_api.company(session)
    return Info(
        company=company.name if company else "",
        phone=company.phone if company else None,
        email=company.email if company else None,
        imprint_url=conf.imprint_url,
        privacy_url=conf.privacy_url,
        # sobald es eine Belehrung gibt, auch wenn neue Bestellungen wieder abgeschaltet sind:
        # Für laufende Verträge muss der Widerruf möglich bleiben
        login=await accounts.anyone(session),
        withdrawal=any(d.kind == "withdrawal" for d in await legal_documents(session)),
    )


async def view_of(session, settings, ref: Ref) -> View:
    item = await _load(session, settings, ref)
    conf = await core_api.module_settings(session, settings, PortalSettings)
    info = await info_of(session, conf)
    return View(
        **info.model_dump(),
        base=ref.base,
        title=item.title,
        reference=item.reference,
        message=item.message,
        files=[FileView(**vars(f)) for f in item.files],
        files_as_list=item.files_as_list,
        actions=[ActionView(**vars(a)) for a in item.actions],
        result=ResultView(**vars(item.result)) if item.result else None,
        notice=item.notice,
        lines=[LineView(**vars(x)) for x in item.lines],
        shipping=[ShippingView(**vars(s)) for s in item.shipping],
        total=item.total,
        total_note=item.total_note,
        hints=list(item.hints),
        documents=[
            DocumentView(
                id=d.id,
                filename=d.filename,
                content_type=d.content_type,
                size=d.size,
                kind=d.kind,
                label=DOCUMENT_LABEL[d.kind],
            )
            for d in await withdrawals.documents(session)
            if d.kind in item.legal
        ],
        order_info=conf.order_info if item.order_info else None,
        contract=item.contract.reference if item.contract else None,
    )


@router.post("/open", response_model=View)
async def open_link(data: OpenIn, request: Request, response: Response) -> View:
    settings = request.app.state.settings
    async with _access(request, data.token) as (session, link, handler):
        view = await view_of(session, settings, _link_ref(link, handler))
        link.last_opened_at = links.now()
        link.first_opened_at = link.first_opened_at or link.last_opened_at
        await session.commit()
        response.set_cookie(
            _cookie(link.id),
            data.token,
            path=f"/api/portal/links/{link.id}",
            httponly=True,
            secure=settings.cookie_secure,
            samesite="strict",
        )
        response.headers["Cache-Control"] = "no-store"
        return view


@router.get("/links/{link_id}/files/{file_id}")
async def show_file(link_id: uuid.UUID, file_id: uuid.UUID, request: Request) -> Response:
    """Datei zum Ansehen im Browser, auch in der Seite eingebettet."""
    token = request.cookies.get(_cookie(link_id))
    async with _access(request, token) as (session, link, handler):
        ref = _link_ref(link, handler)
        return await file_response(session, request.app.state.settings, ref, file_id)


async def file_response(session, settings, ref: Ref, file_id: uuid.UUID) -> Response:
    found = await ref.handler.read_file(session, settings, ref.target_id, file_id)
    if found is None:
        item = await ref.handler.load(session, ref.target_id)
        found = await withdrawals.read_document(
            session, settings, file_id, item.legal if item else ()
        )
    if found is None or found[0].content_type not in SHOWABLE:
        raise HTTPException(404, "Datei nicht gefunden")
    file, data = found
    return Response(
        content=data,
        media_type=file.content_type,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{url_quote(file.filename)}",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "SAMEORIGIN",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/links/{link_id}/answer", response_model=View)
async def answer(link_id: uuid.UUID, data: AnswerIn, request: Request) -> View:
    token = request.cookies.get(_cookie(link_id))
    async with _access(request, token) as (session, link, handler):
        ref = _link_ref(link, handler)
        return await save_answer(session, request.app.state.settings, ref, data)


async def save_answer(session, settings, ref: Ref, data: AnswerIn) -> View:
    item = await _load(session, settings, ref)
    action = next((a for a in item.actions if a.key == data.action), None)
    if action is None:
        raise HTTPException(409, item.notice or "Das ist nicht mehr möglich.")
    if action.comment == "required" and not data.comment:
        core_api.raise_errors([(("body", "comment"), "Bitte beschreiben Sie die Änderung")])
    if missing := [text for key, text in action.checks if key not in data.checks]:
        core_api.raise_errors([(("body", "checks"), f"Bitte bestätigen: {missing[0]}")])
    if data.documents is not None and action.checks:
        shown = {d.id for d in await withdrawals.documents(session) if d.kind in item.legal}
        if shown != set(data.documents):
            raise HTTPException(
                409, "Unsere Unterlagen haben sich geändert. Bitte laden Sie die Seite neu."
            )
    try:
        await ref.handler.answer(
            session,
            settings,
            ref.target_id,
            action=action.key,
            name=data.name,
            comment=data.comment or None,
            email=ref.email,
        )
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return await view_of(session, settings, ref)


# ---------- Ohne Link: Startseite und Widerruf ----------


@asynccontextmanager
async def only_tenant(request: Request) -> AsyncIterator:
    """Sitzung des Betriebs, dem das Portal gehört. Bei mehreren Mandanten mit Portal ist er ohne
    Link nicht erkennbar."""
    tenants = await core_api.portal_tenants(request, MODULE_ID)
    if len(tenants) != 1:
        raise HTTPException(404, "Bitte öffnen Sie den Link aus unserer E-Mail.")
    async with core_api.portal_session(request, tenants[0], MODULE_ID) as session:
        yield session


@router.get("/info", response_model=Info)
async def info(request: Request) -> Info:
    async with only_tenant(request) as session:
        conf = await core_api.module_settings(session, request.app.state.settings, PortalSettings)
        return await info_of(session, conf)


@router.post("/withdraw", response_model=WithdrawOut, status_code=201)
async def withdraw(data: WithdrawIn, request: Request) -> WithdrawOut:
    """Widerruf eines Verbrauchers. Er wird immer angenommen, auch wenn kein Vertrag dazu gefunden
    wird; ob er wirksam ist, prüft der Betrieb. Die Antwort verrät nicht, ob es den Vertrag gibt."""
    ip = request.client.host if request.client else "?"
    if WITHDRAWALS.blocked(ip):
        raise HTTPException(429, TOO_MANY)
    WITHDRAWALS.hit(ip)
    settings = request.app.state.settings
    if data.token:
        async with _access(request, data.token) as (session, link, handler):
            found = withdrawals.Found(link.kind, link.target_id, handler)
            return await _receive(session, settings, data, found)
    async with only_tenant(request) as session:
        return await _receive(session, settings, data, None)


async def _receive(session, settings, data: WithdrawIn, found) -> WithdrawOut:
    if await withdrawals.too_many(session, str(data.email)):
        raise HTTPException(429, TOO_MANY)
    row, mailed = await withdrawals.receive(
        session,
        settings,
        name=data.name,
        contract=data.contract,
        scope=data.scope or None,
        email=str(data.email),
        found=found,
    )
    return WithdrawOut(
        received_at=row.received_at,
        name=row.name,
        contract=row.contract,
        scope=row.scope,
        email=row.email,
        mailed=mailed,
    )
