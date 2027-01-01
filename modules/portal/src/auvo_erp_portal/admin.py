"""Routen im ERP: Rechtstexte hinterlegen und Widerrufe bearbeiten (/api/portal/…, seit 0.86)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select, update

from . import accounts, links, withdrawals
from .models import PortalAccess, PortalDocument, PortalWithdrawal
from .public import DOCUMENT_LABEL, available, consumer_gaps

READ = [core_api.require("portal.read")]
WRITE = [core_api.require("portal.write")]
MAX_MB = 5
# Art nach dem Inhalt; Bilder nur für die Mitteilung zur Gewährleistung, sie wird direkt angezeigt
TYPES = {
    b"%PDF-": "application/pdf",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
}

router = APIRouter(tags=["Kundenportal"])


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: Literal["terms", "withdrawal", "warranty"]
    filename: str
    size: int
    created_at: datetime


class StateOut(BaseModel):
    url: str | None
    documents: list[DocumentOut]
    consumer_gaps: list[str]  # leer: Privatkunden können online bestellen


class WithdrawalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    contract: str
    scope: str | None
    email: str
    received_at: datetime
    path: str | None
    party_id: uuid.UUID | None
    handled_at: datetime | None
    handled_by: str | None
    note: str | None


class HandleIn(BaseModel):
    done: bool
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None


async def _state(session, settings) -> StateOut:
    return StateOut(
        url=settings.portal_url,
        documents=[DocumentOut.model_validate(d) for d in await withdrawals.documents(session)],
        consumer_gaps=await consumer_gaps(session, settings),
    )


@router.get("/state", response_model=StateOut, dependencies=READ)
async def state(request: Request, session: core_api.Session) -> StateOut:
    return await _state(session, request.app.state.settings)


@router.post("/documents", response_model=StateOut, status_code=201, dependencies=WRITE)
async def upload(
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    kind: Annotated[Literal["terms", "withdrawal", "warranty"], Form()],
    file: Annotated[UploadFile, File()],
) -> StateOut:
    """Rechtstext hinterlegen; ersetzt den bisherigen dieser Art."""
    settings = request.app.state.settings
    data = await file.read(MAX_MB * 1024 * 1024 + 1)
    if len(data) > MAX_MB * 1024 * 1024:
        core_api.raise_errors([(("body", "file"), f"Höchstens {MAX_MB} MB")])
    content_type = next((t for magic, t in TYPES.items() if data.startswith(magic)), None)
    if content_type is None or (kind != "warranty" and content_type != "application/pdf"):
        allowed = "PDF, PNG oder JPEG" if kind == "warranty" else "PDF"
        core_api.raise_errors([(("body", "file"), f"Bitte als {allowed} hochladen")])
    name = file.filename or f"{DOCUMENT_LABEL[kind]}.pdf"
    stored = await core_api.save_file(
        session,
        settings,
        filename=name,
        data=data,
        content_type=content_type,
        created_by=auth.user_id,
    )
    await session.execute(
        update(PortalDocument)
        .where(PortalDocument.kind == kind, PortalDocument.replaced_at.is_(None))
        .values(replaced_at=links.now())
    )
    doc = PortalDocument(
        kind=kind,
        file_id=stored.id,
        filename=stored.filename,
        content_type=content_type,
        size=stored.size,
        sha256=stored.sha256,
        created_by=auth.user_id,
    )
    session.add(doc)
    await session.flush()
    core_api.record_event(
        session,
        action="portal.document.stored",
        summary=f"Kundenportal: {DOCUMENT_LABEL[kind]} hinterlegt ({stored.filename})",
        entity_type="portal.document",
        entity_id=doc.id,
    )
    await session.commit()
    return await _state(session, settings)


@router.get("/documents/{document_id}/content", dependencies=READ)
async def content(document_id: uuid.UUID, request: Request, session: core_api.Session) -> Response:
    doc = await session.get(PortalDocument, document_id)
    if doc is None:
        raise HTTPException(404, "Datei nicht gefunden")
    _, data = await core_api.read_file(session, request.app.state.settings, doc.file_id)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(doc.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/withdrawals", response_model=list[WithdrawalOut], dependencies=READ)
async def list_withdrawals(session: core_api.Session) -> list[PortalWithdrawal]:
    """Offene zuerst, dann die letzten bearbeiteten."""
    return list(
        await session.scalars(
            select(PortalWithdrawal)
            .order_by(PortalWithdrawal.handled_at.is_not(None), PortalWithdrawal.received_at.desc())
            .limit(200)
        )
    )


@router.post(
    "/withdrawals/{withdrawal_id}/handle", response_model=WithdrawalOut, dependencies=WRITE
)
async def handle(
    withdrawal_id: uuid.UUID, data: HandleIn, session: core_api.Session, auth: core_api.Auth
) -> PortalWithdrawal:
    row = await session.get(PortalWithdrawal, withdrawal_id)
    if row is None:
        raise HTTPException(404, "Widerruf nicht gefunden")
    row.note = data.note or None
    row.handled_at = links.now() if data.done else None
    row.handled_by = auth.email if data.done else None
    core_api.record_event(
        session,
        action="portal.withdrawal.handled" if data.done else "portal.withdrawal.reopened",
        summary=f"Widerruf {row.contract}: {'bearbeitet' if data.done else 'wieder offen'}",
        entity_type=withdrawals.KIND,
        entity_id=row.id,
    )
    await session.commit()
    await session.refresh(row)
    return row


# ---------- Zugänge zur Übersicht (seit 0.87) ----------


class AccessOut(BaseModel):
    """Person, die sich anmelden kann oder könnte. contact_id leer: allgemeine Adresse."""

    party_id: uuid.UUID
    contact_id: uuid.UUID | None
    name: str
    email: str | None
    enabled: bool
    invited_at: datetime | None = None
    last_login_at: datetime | None = None


class PartyAccessOut(BaseModel):
    ready: bool  # Portal eingerichtet
    people: list[AccessOut]


class AccessIn(BaseModel):
    contact_id: uuid.UUID | None = None
    enabled: bool


class InviteIn(BaseModel):
    contact_id: uuid.UUID | None = None


def _people(party: core_api.PartyInfo, rows: list[PortalAccess]) -> list[AccessOut]:
    by_contact = {r.contact_id: r for r in rows}

    def one(contact_id, name, email) -> AccessOut:
        row = by_contact.get(contact_id)
        return AccessOut(
            party_id=party.id,
            contact_id=contact_id,
            name=name,
            email=email,
            enabled=row is not None,
            invited_at=row.invited_at if row else None,
            last_login_at=row.last_login_at if row else None,
        )

    general = party.display_name if party.kind == "person" else "Allgemeine Adresse"
    return [one(None, general, party.email)] + [
        one(c.id, " ".join(x for x in (c.first_name, c.last_name) if x), c.email)
        for c in party.contacts
    ]


async def _rows(session, party_id: uuid.UUID) -> list[PortalAccess]:
    return list(
        await session.scalars(select(PortalAccess).where(PortalAccess.party_id == party_id))
    )


async def _party(session, party_id: uuid.UUID) -> core_api.PartyInfo:
    party = await core_api.get_party(session, party_id)
    if party is None:
        raise HTTPException(404, "Kunde nicht gefunden")
    return party


async def _party_access(session, settings, party: core_api.PartyInfo) -> PartyAccessOut:
    return PartyAccessOut(
        ready=await available(session, settings),
        people=_people(party, await _rows(session, party.id)),
    )


@router.get("/access", response_model=list[AccessOut], dependencies=READ)
async def list_access(session: core_api.Session) -> list[AccessOut]:
    """Alle freigeschalteten Personen."""
    rows: dict[uuid.UUID, list[PortalAccess]] = {}
    for row in await session.scalars(select(PortalAccess).order_by(PortalAccess.created_at)):
        rows.setdefault(row.party_id, []).append(row)
    out = []
    for party_id, found in rows.items():
        party = await _party(session, party_id)
        for p in _people(party, found):
            if p.enabled:
                same = p.name == party.display_name
                name = p.name if same else f"{party.display_name}: {p.name}"
                out.append(p.model_copy(update={"name": name}))
    return sorted(out, key=lambda p: p.name.lower())


@router.get("/parties/{party_id}/access", response_model=PartyAccessOut, dependencies=READ)
async def party_access(
    party_id: uuid.UUID, request: Request, session: core_api.Session
) -> PartyAccessOut:
    party = await _party(session, party_id)
    return await _party_access(session, request.app.state.settings, party)


def _person(party: core_api.PartyInfo, rows: list[PortalAccess], contact_id) -> AccessOut:
    found = next((p for p in _people(party, rows) if p.contact_id == contact_id), None)
    if found is None:
        raise HTTPException(404, "Ansprechpartner nicht gefunden")
    return found


@router.put("/parties/{party_id}/access", response_model=PartyAccessOut, dependencies=WRITE)
async def set_access(
    party_id: uuid.UUID,
    data: AccessIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> PartyAccessOut:
    """Person für die Übersicht freischalten oder sperren."""
    party = await _party(session, party_id)
    rows = await _rows(session, party.id)
    person = _person(party, rows, data.contact_id)
    if data.enabled and not person.email:
        raise HTTPException(409, "Dafür fehlt eine E-Mail-Adresse")
    if data.enabled and party.archived:
        raise HTTPException(409, "Der Kunde ist archiviert")
    if data.enabled != person.enabled:
        if data.enabled:
            session.add(
                PortalAccess(party_id=party.id, contact_id=data.contact_id, created_by=auth.user_id)
            )
        else:
            await session.delete(next(r for r in rows if r.contact_id == data.contact_id))
            if person.email:
                await accounts.forget_logins(session, person.email)
        word = "freigeschaltet" if data.enabled else "gesperrt"
        core_api.record_event(
            session,
            action="portal.access.granted" if data.enabled else "portal.access.revoked",
            summary=f"Kundenportal: {person.name} ({person.email}) {word}",
            entity_type="party",
            entity_id=party.id,
        )
        await session.commit()
    return await _party_access(session, request.app.state.settings, party)


@router.post("/parties/{party_id}/access/invite", response_model=PartyAccessOut, dependencies=WRITE)
async def invite(
    party_id: uuid.UUID,
    data: InviteIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> PartyAccessOut:
    """Mail mit der Adresse des Portals an eine freigeschaltete Person."""
    settings = request.app.state.settings
    party = await _party(session, party_id)
    rows = await _rows(session, party.id)
    person = _person(party, rows, data.contact_id)
    if not person.enabled or not person.email:
        raise HTTPException(409, "Bitte zuerst freischalten")
    if not await available(session, settings):
        raise HTTPException(409, "Das Kundenportal ist nicht eingerichtet")
    company = await core_api.company(session)
    try:
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            to=[person.email],
            subject="Ihr Zugang zu unserem Kundenportal",
            body="\n".join(
                [
                    "Guten Tag,",
                    "",
                    "in unserem Kundenportal sehen Sie Ihre Angebote, Aufträge und Rechnungen:",
                    f"{settings.portal_url.rstrip('/')}/",
                    "",
                    f"Melden Sie sich dort mit {person.email} an. Sie bekommen jedes Mal einen "
                    "Code per Mail, ein Passwort brauchen Sie nicht.",
                    "",
                    "Mit freundlichen Grüßen",
                    company.name if company else "",
                ]
            ),
            party_id=party.id,
            created_by=auth.user_id,
        )
    except core_api.MailNotConfigured as exc:
        raise HTTPException(409, "Es ist noch kein Mailkonto eingerichtet") from exc
    next(r for r in rows if r.contact_id == data.contact_id).invited_at = links.now()
    await session.commit()
    return await _party_access(session, settings, party)
