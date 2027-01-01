"""Briefe an Kunden aus der Kundenakte (/api/parties/{id}/letters) und Briefvorlagen
(/api/letter-templates)."""

import uuid
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..access.deps import require, require_any
from ..audit.service import record
from ..auth.deps import Auth
from ..auth.models import User
from ..deps import Session
from ..documents.pdf import PdfError
from ..documents.service import DocumentError
from ..files.models import StoredFile
from ..files.service import read_file
from ..mail.customer import VARIABLES, check_template, render_customer, sample_values, values_for
from ..mail.service import now
from ..parties.models import Contact, Party
from ..tenants.models import Tenant
from .models import Letter, LetterTemplate
from .schemas import (
    LetterIn,
    LetterOut,
    LetterRenderIn,
    LetterRenderOut,
    LetterTemplateIn,
    LetterTemplateOut,
    LetterTemplatePreviewIn,
)
from .service import create_letter, letter_filename, render_letter

READ = [require("parties.read")]
WRITE = [require("parties.letter")]
MANAGE = [require("settings.manage")]

router = APIRouter(prefix="/parties/{party_id}/letters", tags=["Briefe"])
templates_router = APIRouter(prefix="/letter-templates", tags=["Briefe"])


def _download(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


def _field_errors(errors: dict[str, str]) -> HTTPException:
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        [{"type": "value_error", "loc": ["body", k], "msg": v} for k, v in errors.items()],
    )


async def _party(session: AsyncSession, party_id: uuid.UUID) -> Party:
    party = await session.get(Party, party_id)
    if party is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kunde nicht gefunden")
    return party


async def _contact(
    session: AsyncSession, party: Party, contact_id: uuid.UUID | None
) -> Contact | None:
    if contact_id is None:
        return None
    contact = await session.get(Contact, contact_id)
    if contact is None or contact.party_id != party.id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Ansprechpartner gehört nicht zu diesem Kunden"
        )
    return contact


def _document_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, PdfError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


async def _out(session: AsyncSession, letter: Letter) -> LetterOut:
    stored = await session.get(StoredFile, letter.file_id)
    contact = await session.get(Contact, letter.contact_id) if letter.contact_id else None
    author = await session.get(User, letter.created_by) if letter.created_by else None
    return LetterOut(
        id=letter.id,
        party_id=letter.party_id,
        contact_id=letter.contact_id,
        contact_name=" ".join(x for x in (contact.first_name, contact.last_name) if x)
        if contact
        else None,
        letter_date=letter.letter_date,
        subject=letter.subject,
        body=letter.body,
        filename=stored.filename if stored else "",
        size=stored.size if stored else 0,
        author=author.display_name if author else None,
        created_at=letter.created_at,
    )


# ---------- Briefe in der Kundenakte ----------


@router.get("", response_model=list[LetterOut], dependencies=READ)
async def list_letters(party_id: uuid.UUID, session: Session) -> list[LetterOut]:
    await _party(session, party_id)
    letters = await session.scalars(
        select(Letter)
        .where(Letter.party_id == party_id)
        .order_by(Letter.letter_date.desc(), Letter.created_at.desc())
        .limit(200)
    )
    return [await _out(session, letter) for letter in letters.all()]


@router.post("/preview", dependencies=WRITE)
async def preview_letter(
    party_id: uuid.UUID, data: LetterIn, request: Request, session: Session, auth: Auth
) -> Response:
    """Brief als PDF ansehen, ohne ihn abzulegen."""
    party = await _party(session, party_id)
    contact = await _contact(session, party, data.contact_id)
    try:
        pdf = await render_letter(
            session,
            request.app.state.settings,
            party_id=party.id,
            contact_id=contact.id if contact else None,
            user_id=auth.user_id,
            letter_date=data.letter_date,
            subject=data.subject,
            body=data.body,
        )
    except (DocumentError, PdfError) as exc:
        raise _document_errors(exc) from exc
    return _download(pdf, "Vorschau " + letter_filename(data.letter_date, data.subject))


@router.post("", response_model=LetterOut, status_code=status.HTTP_201_CREATED, dependencies=WRITE)
async def add_letter(
    party_id: uuid.UUID, data: LetterIn, request: Request, session: Session, auth: Auth
) -> LetterOut:
    """Brief erzeugen und in der Akte ablegen. Danach unveränderbar."""
    party = await _party(session, party_id)
    contact = await _contact(session, party, data.contact_id)
    try:
        letter = await create_letter(
            session,
            request.app.state.settings,
            party_id=party.id,
            contact_id=contact.id if contact else None,
            user_id=auth.user_id,
            letter_date=data.letter_date,
            subject=data.subject,
            body=data.body,
        )
    except (DocumentError, PdfError) as exc:
        raise _document_errors(exc) from exc
    record(
        session,
        tenant_id=auth.tenant_id,
        category="data",
        action="party.letter_created",
        summary=f"Brief „{letter.subject}“ vom {data.letter_date.strftime('%d.%m.%Y')} erstellt",
        entity_type="party",
        entity_id=party.id,
    )
    await session.commit()
    await session.refresh(letter)
    return await _out(session, letter)


@router.post("/render", response_model=LetterRenderOut, dependencies=WRITE)
async def render_template(
    party_id: uuid.UUID, data: LetterRenderIn, session: Session, auth: Auth
) -> LetterRenderOut:
    """Briefvorlage mit den Daten dieses Kunden füllen (Text bleibt danach bearbeitbar)."""
    party = await _party(session, party_id)
    contact = await _contact(session, party, data.contact_id)
    template = await session.get(LetterTemplate, data.template_id)
    if template is None or template.archived_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vorlage nicht gefunden")
    tenant = await session.get(Tenant, auth.tenant_id)
    values = values_for(
        party, contact, user_name=auth.display_name, tenant_name=tenant.name if tenant else ""
    )
    try:
        subject, body = render_customer(template.subject, template.body, values)
    except Exception as exc:  # noqa: BLE001 – Vorlage wurde beim Speichern geprüft
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Vorlage fehlerhaft: {exc}"
        ) from exc
    return LetterRenderOut(subject=subject, body=body)


@router.get("/{letter_id}/pdf", dependencies=READ)
async def download_letter(
    party_id: uuid.UUID, letter_id: uuid.UUID, request: Request, session: Session
) -> Response:
    letter = await session.get(Letter, letter_id)
    if letter is None or letter.party_id != party_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Brief nicht gefunden")
    stored = await session.get(StoredFile, letter.file_id)
    if stored is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Datei nicht gefunden")
    return _download(await read_file(session, request.app.state.settings, stored), stored.filename)


# ---------- Briefvorlagen ----------


@templates_router.get(
    "/variables",
    response_model=dict[str, str],
    dependencies=[require_any("parties.letter", "settings.manage")],
)
async def template_variables() -> dict[str, str]:
    return VARIABLES


@templates_router.get(
    "",
    response_model=list[LetterTemplateOut],
    dependencies=[require_any("parties.letter", "settings.manage")],
)
async def list_templates(session: Session, archived: bool = False) -> list[LetterTemplate]:
    stmt = select(LetterTemplate).order_by(LetterTemplate.name)
    if not archived:
        stmt = stmt.where(LetterTemplate.archived_at.is_(None))
    return list((await session.scalars(stmt)).all())


async def _template(session: AsyncSession, template_id: uuid.UUID) -> LetterTemplate:
    t = await session.get(LetterTemplate, template_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vorlage nicht gefunden")
    return t


async def _save(session: AsyncSession, t: LetterTemplate, data: LetterTemplateIn) -> LetterTemplate:
    if errors := check_template(data.subject, data.body):
        raise _field_errors(errors)
    t.name, t.subject, t.body = data.name.strip(), data.subject, data.body
    session.add(t)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Eine Briefvorlage mit diesem Namen gibt es schon"
        ) from exc
    await session.refresh(t)
    return t


@templates_router.post(
    "",
    response_model=LetterTemplateOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=MANAGE,
)
async def create_template(data: LetterTemplateIn, session: Session) -> LetterTemplate:
    return await _save(session, LetterTemplate(), data)


@templates_router.put("/{template_id}", response_model=LetterTemplateOut, dependencies=MANAGE)
async def update_template(
    template_id: uuid.UUID, data: LetterTemplateIn, session: Session
) -> LetterTemplate:
    return await _save(session, await _template(session, template_id), data)


@templates_router.post(
    "/{template_id}/archive", response_model=LetterTemplateOut, dependencies=MANAGE
)
async def archive_template(
    template_id: uuid.UUID, session: Session, restore: bool = False
) -> LetterTemplate:
    """Archivieren statt löschen (bzw. mit restore=true wiederherstellen)."""
    t = await _template(session, template_id)
    t.archived_at = None if restore else now()
    await session.commit()
    await session.refresh(t)
    return t


@templates_router.post("/preview", response_model=LetterRenderOut, dependencies=MANAGE)
async def preview_template(data: LetterTemplatePreviewIn) -> LetterRenderOut:
    """Vorlage mit Beispielwerten füllen (Platzhalter prüfen)."""
    if errors := check_template(data.subject, data.body):
        raise _field_errors(errors)
    subject, body = render_customer(data.subject, data.body, sample_values())
    return LetterRenderOut(subject=subject, body=body)
