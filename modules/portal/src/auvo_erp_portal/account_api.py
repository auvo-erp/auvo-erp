"""Routen der Übersicht im Kundenportal (seit 0.87): Einmalcode, Anmeldung, Vorgänge."""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from auvo_erp import core_api
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, StringConstraints
from sqlalchemy import func, update

from . import MODULE_ID, accounts, links
from .api import (
    AnswerIn,
    Info,
    Ref,
    View,
    file_response,
    info_of,
    only_tenant,
    save_answer,
    view_of,
)
from .models import PortalLink
from .settings import PortalSettings

BASE = "/api/portal/account"
SESSION_COOKIE = "auvo_portal_account"
LOGIN_COOKIE = "auvo_portal_login"
# Codes je Absender und je Adresse; ob die Adresse Zugang hat, darf die Meldung nicht verraten
REQUESTS = core_api.Throttle(limit=20, window_seconds=3600)
ADDRESSES = core_api.Throttle(limit=5, window_seconds=3600)
GUESSES = core_api.Throttle(limit=30, window_seconds=600)
TOO_MANY = "Zu viele Versuche. Bitte warten Sie eine Weile."
WRONG = "Der Code stimmt nicht oder ist abgelaufen."

router = APIRouter(prefix="/account", tags=["Kundenportal"])


class CodeIn(BaseModel):
    email: EmailStr


class LoginIn(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]


class EntryView(BaseModel):
    kind: str
    id: uuid.UUID
    group: str
    title: str
    text: str | None
    party: str | None  # nur, wenn jemand mehrere Kunden sieht
    day: date | None
    amount: str
    status: str
    tone: str
    todo: bool


class AccountView(Info):
    person: str
    entries: list[EntryView]
    more: bool  # ältere Vorgänge fehlen


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _cookie(request: Request, response: Response, name: str, value: str, age: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=age,
        path=BASE,
        httponly=True,
        secure=request.app.state.settings.cookie_secure,
        samesite="strict",
    )


@router.post("/code", status_code=202)
async def request_code(
    data: CodeIn, request: Request, response: Response, tasks: BackgroundTasks
) -> dict:
    """Code anfordern. Antwort und Dauer sind für jede Adresse gleich, verschickt wird danach."""
    email = str(data.email)
    ip = _ip(request)
    if REQUESTS.blocked(ip) or ADDRESSES.blocked(email.lower()):
        raise HTTPException(429, TOO_MANY)
    REQUESTS.hit(ip)
    ADDRESSES.hit(email.lower())
    async with only_tenant(request) as session:
        tenant_id = session.info["tenant_id"]
    token = links.new_token(tenant_id)
    _cookie(request, response, LOGIN_COOKIE, token, accounts.CODE_MINUTES * 60)
    tasks.add_task(_send, request, tenant_id, token, email)
    return {"minutes": accounts.CODE_MINUTES}


async def _send(request: Request, tenant_id: uuid.UUID, token: str, email: str) -> None:
    async with core_api.portal_session(request, tenant_id, MODULE_ID) as session:
        await accounts.send_code(session, token, email)


@router.post("/login", status_code=204)
async def login(data: LoginIn, request: Request) -> Response:
    ip = _ip(request)
    if GUESSES.blocked(ip):
        raise HTTPException(429, TOO_MANY)
    token = request.cookies.get(LOGIN_COOKIE)
    tenant_id = links.tenant_of(token or "")
    found = None
    if token and tenant_id:
        try:
            async with core_api.portal_session(request, tenant_id, MODULE_ID) as session:
                found = await accounts.log_in(session, token, data.code)
        except LookupError:
            found = None
    if found is None:
        GUESSES.hit(ip)
        raise HTTPException(400, WRONG)
    response = Response(status_code=204)
    _cookie(request, response, SESSION_COOKIE, found, accounts.SESSION_HOURS * 3600)
    response.delete_cookie(LOGIN_COOKIE, path=BASE)
    return response


@asynccontextmanager
async def _person(request: Request) -> AsyncIterator[tuple]:
    """Sitzung und angemeldeter Kunde, sonst 401."""
    expired = HTTPException(401, "Bitte melden Sie sich an.")
    token = request.cookies.get(SESSION_COOKIE)
    tenant_id = links.tenant_of(token or "")
    if token is None or tenant_id is None:
        raise expired
    try:
        async with core_api.portal_session(request, tenant_id, MODULE_ID) as session:
            person = await accounts.current(session, token)
            if person is None:
                raise expired
            yield session, person
    except LookupError as exc:
        if type(exc) is not LookupError:  # KeyError u. a. sind Programmfehler, nicht verstecken
            raise
        raise HTTPException(404, "Vorgang nicht gefunden") from exc


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    try:
        async with _person(request) as (session, _):
            await accounts.log_out(session, token)
    except HTTPException:
        pass  # war schon abgemeldet
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path=BASE)
    return response


@router.get("", response_model=AccountView)
async def overview(request: Request, response: Response) -> AccountView:
    response.headers["Cache-Control"] = "no-store"
    async with _person(request) as (session, person):
        conf = await core_api.module_settings(session, request.app.state.settings, PortalSettings)
        info = await info_of(session, conf)
        rows, more = await accounts.entries(session, person)
        several = len(person.parties) > 1
        return AccountView(
            **info.model_dump(),
            person=person.email if several else next(iter(person.parties.values())),
            entries=[
                EntryView(
                    kind=kind,
                    id=e.id,
                    group=e.group,
                    title=e.title,
                    text=e.text,
                    party=person.parties[e.party_id] if several else None,
                    day=e.day,
                    amount=e.amount,
                    status=e.status,
                    tone=e.tone,
                    todo=e.todo,
                )
                for kind, e in rows
                if e.party_id in person.parties
            ],
            more=more,
        )


@asynccontextmanager
async def _item(request: Request, kind: str, target_id: uuid.UUID) -> AsyncIterator[tuple]:
    async with _person(request) as (session, person):
        found = await accounts.visible(session, person, kind, target_id)
        if found is None:
            raise LookupError
        handler, entry = found
        yield (
            session,
            Ref(kind, target_id, handler, f"{BASE}/{kind}/{target_id}", person.email),
            entry,
        )


@router.get("/{kind}/{target_id}", response_model=View)
async def open_item(kind: str, target_id: uuid.UUID, request: Request, response: Response) -> View:
    response.headers["Cache-Control"] = "no-store"
    async with _item(request, kind, target_id) as (session, ref, _):
        view = await view_of(session, request.app.state.settings, ref)
        # zählt im ERP als geöffnet, auch wenn der Kunde nicht den Link aus der Mail nimmt
        await session.execute(
            update(PortalLink)
            .where(PortalLink.kind == kind, PortalLink.target_id == target_id)
            .values(
                last_opened_at=links.now(),
                first_opened_at=func.coalesce(PortalLink.first_opened_at, links.now()),
            )
        )
        await session.commit()
        return view


@router.get("/{kind}/{target_id}/files/{file_id}")
async def show_file(
    kind: str, target_id: uuid.UUID, file_id: uuid.UUID, request: Request
) -> Response:
    async with _item(request, kind, target_id) as (session, ref, _):
        return await file_response(session, request.app.state.settings, ref, file_id)


@router.post("/{kind}/{target_id}/answer", response_model=View)
async def answer(kind: str, target_id: uuid.UUID, data: AnswerIn, request: Request) -> View:
    async with _item(request, kind, target_id) as (session, ref, entry):
        # Beleg, wer geantwortet hat: der Name ist frei eingegeben, die Adresse geprüft
        core_api.record_event(
            session,
            action="portal.account.answer",
            summary=f"Kundenportal: {ref.email} hat geantwortet ({entry.title})",
            entity_type=kind,
            entity_id=target_id,
        )
        return await save_answer(session, request.app.state.settings, ref, data)
