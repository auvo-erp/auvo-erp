"""Mails an Kunden aus der Kundenakte: /api/parties/{party_id}/mails

Lesen mit `parties.read`, Schreiben und Senden mit `parties.mail`. Gesendet wird über den
Postausgang (Worker); die Mail samt Anhängen bleibt als Geschäftsbrief im Archiv.
"""

import json
import uuid
from datetime import datetime
from typing import Annotated
from urllib.parse import quote

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access.deps import require
from ..audit.service import record
from ..auth.deps import Auth
from ..auth.models import User
from ..deps import Session
from ..fields.validation import raise_errors
from ..files.models import StoredFile
from ..files.service import read_file, save_file
from ..parties.models import Contact, Party
from ..tenants.models import Tenant
from .customer import blocked, render_customer, values_for
from .models import CustomerTemplate, MailAccount, MailAttachment, OutboxMail
from .schemas import PURPOSES
from .service import enqueue

router = APIRouter(prefix="/parties/{party_id}", tags=["Kundenmail"])

READ = [require("parties.read")]
SEND = [require("parties.mail")]


# ---------- Schemas ----------


class AttachmentOut(BaseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size: int


class PartyMailItem(BaseModel):
    id: uuid.UUID
    status: str
    to_addrs: list[str]
    cc_addrs: list[str]
    subject: str
    from_address: str | None
    contact_id: uuid.UUID | None
    created_at: datetime
    sent_at: datetime | None
    last_error: str | None
    author: str | None
    attachments: int


class PartyMailDetail(PartyMailItem):
    bcc_addrs: list[str]
    body_text: str
    files: list[AttachmentOut]


class RecipientOption(BaseModel):
    email: str
    label: str
    contact_id: uuid.UUID | None


class AccountOption(BaseModel):
    purpose: str
    label: str
    from_address: str


class TemplateOption(BaseModel):
    id: uuid.UUID
    name: str
    purpose: str


class MailOptions(BaseModel):
    recipients: list[RecipientOption]
    accounts: list[AccountOption]
    templates: list[TemplateOption]
    my_email: str
    max_attachments_mb: int


class RenderIn(BaseModel):
    template_id: uuid.UUID
    contact_id: uuid.UUID | None = None


class RenderOut(BaseModel):
    subject: str
    body: str
    purpose: str


class PartyMailIn(BaseModel):
    to: list[str] = Field(min_length=1, max_length=20)
    cc: list[str] = Field(default_factory=list, max_length=20)
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=50000)
    purpose: str = "general"
    contact_id: uuid.UUID | None = None
    # Blindkopie an mich (statt „Gesendet“-Ordner im Mailprogramm)
    bcc_me: bool = True


# ---------- Hilfen ----------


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
        raise_errors([(("body", "contact_id"), "Ansprechpartner gehört nicht zu diesem Kunden")])
    return contact


def _emails(values: list[str], field: str, errors: list) -> list[str]:
    result: list[str] = []
    for i, raw in enumerate(values):
        try:
            addr = validate_email(raw.strip(), check_deliverability=False).normalized
        except EmailNotValidError:
            errors.append((("body", field, i), f"Keine gültige E-Mail-Adresse: {raw}"))
            continue
        if addr.lower() not in (r.lower() for r in result):
            result.append(addr)
    return result


def _item(m: OutboxMail, author: str | None, attachments: int) -> dict:
    return {
        "id": m.id,
        "status": m.status,
        "to_addrs": m.to_addrs,
        "cc_addrs": m.cc_addrs,
        "subject": m.subject,
        "from_address": m.from_address,
        "contact_id": m.contact_id,
        "created_at": m.created_at,
        "sent_at": m.sent_at,
        "last_error": m.last_error,
        "author": author,
        "attachments": attachments,
    }


# ---------- Verlauf ----------


@router.get("/mails", response_model=list[PartyMailItem], dependencies=READ)
async def list_party_mails(party_id: uuid.UUID, session: Session) -> list[PartyMailItem]:
    await _party(session, party_id)
    count = (
        select(func.count(MailAttachment.id))
        .where(MailAttachment.mail_id == OutboxMail.id)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(OutboxMail, User.display_name, count)
        .outerjoin(User, User.id == OutboxMail.created_by)
        .where(OutboxMail.party_id == party_id)
        .order_by(OutboxMail.created_at.desc())
        .limit(200)
    )
    return [PartyMailItem(**_item(m, a, n)) for m, a, n in rows.all()]


async def _mail(session: AsyncSession, party_id: uuid.UUID, mail_id: uuid.UUID) -> OutboxMail:
    mail = await session.get(OutboxMail, mail_id)
    if mail is None or mail.party_id != party_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mail nicht gefunden")
    return mail


@router.get("/mails/{mail_id}", response_model=PartyMailDetail, dependencies=READ)
async def get_party_mail(
    party_id: uuid.UUID, mail_id: uuid.UUID, session: Session
) -> PartyMailDetail:
    m = await _mail(session, party_id, mail_id)
    files = (
        await session.execute(
            select(MailAttachment.id, StoredFile)
            .join(StoredFile, StoredFile.id == MailAttachment.file_id)
            .where(MailAttachment.mail_id == m.id)
            .order_by(MailAttachment.position)
        )
    ).all()
    author = (
        await session.scalar(select(User.display_name).where(User.id == m.created_by))
        if m.created_by
        else None
    )
    return PartyMailDetail(
        **_item(m, author, len(files)),
        bcc_addrs=m.bcc_addrs,
        body_text=m.body_text,
        files=[
            AttachmentOut(id=aid, filename=f.filename, content_type=f.content_type, size=f.size)
            for aid, f in files
        ],
    )


@router.get("/mails/{mail_id}/attachments/{attachment_id}", dependencies=READ)
async def download_attachment(
    party_id: uuid.UUID,
    mail_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    session: Session,
) -> Response:
    await _mail(session, party_id, mail_id)
    att = await session.get(MailAttachment, attachment_id)
    if att is None or att.mail_id != mail_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Anhang nicht gefunden")
    stored = await session.get(StoredFile, att.file_id)
    assert stored is not None
    data = await read_file(session, request.app.state.settings, stored)
    # Immer als Download (nie im Browser anzeigen: Anhänge können HTML/Skripte enthalten)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(stored.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ---------- Schreiben ----------


@router.get("/mail-options", response_model=MailOptions, dependencies=SEND)
async def mail_options(
    party_id: uuid.UUID, request: Request, session: Session, auth: Auth
) -> MailOptions:
    """Was das Formular braucht: Empfänger, Mailkonten, Vorlagen."""
    party = await _party(session, party_id)
    recipients: list[RecipientOption] = []
    if party.email:
        recipients.append(
            RecipientOption(email=party.email, label=party.display_name, contact_id=None)
        )
    contacts = await session.scalars(
        select(Contact)
        .where(Contact.party_id == party.id)
        .order_by(Contact.is_primary.desc(), Contact.last_name)
    )
    for c in contacts.all():
        if c.email:
            name = " ".join(p for p in (c.first_name, c.last_name) if p)
            label = f"{name} ({c.position})" if c.position else name
            recipients.append(RecipientOption(email=c.email, label=label, contact_id=c.id))
    accounts = (
        await session.scalars(select(MailAccount).where(MailAccount.is_active.is_(True)))
    ).all()
    order = list(PURPOSES)
    templates = (
        await session.scalars(
            select(CustomerTemplate)
            .where(CustomerTemplate.archived_at.is_(None))
            .order_by(CustomerTemplate.name)
        )
    ).all()
    return MailOptions(
        recipients=recipients,
        accounts=[
            AccountOption(
                purpose=a.purpose,
                label=PURPOSES.get(a.purpose, a.purpose),
                from_address=a.from_address,
            )
            for a in sorted(
                accounts, key=lambda a: order.index(a.purpose) if a.purpose in order else 99
            )
            if a.purpose != "system"
        ],
        templates=[TemplateOption(id=t.id, name=t.name, purpose=t.purpose) for t in templates],
        my_email=auth.email,
        max_attachments_mb=request.app.state.settings.mail_attachments_max_mb,
    )


@router.post("/mails/render", response_model=RenderOut, dependencies=SEND)
async def render_template(
    party_id: uuid.UUID, data: RenderIn, session: Session, auth: Auth
) -> RenderOut:
    """Kundenvorlage mit den Daten dieses Kunden füllen (Text bleibt danach bearbeitbar)."""
    party = await _party(session, party_id)
    contact = await _contact(session, party, data.contact_id)
    template = await session.get(CustomerTemplate, data.template_id)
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
    return RenderOut(subject=subject, body=body, purpose=template.purpose)


@router.post(
    "/mails",
    response_model=PartyMailDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=SEND,
)
async def send_party_mail(
    party_id: uuid.UUID,
    request: Request,
    session: Session,
    auth: Auth,
    data: Annotated[str, Form(description="PartyMailIn als JSON")],
    files: Annotated[list[UploadFile], File()] = [],  # noqa: B006 – FastAPI-Standard
) -> PartyMailDetail:
    """Mail an den Kunden in den Postausgang legen (mit Anhängen)."""
    settings = request.app.state.settings
    try:
        mail_in = PartyMailIn.model_validate(json.loads(data))
    except (ValueError, ValidationError) as exc:
        errors = exc.errors() if isinstance(exc, ValidationError) else []
        raise_errors(
            [(("body", *e["loc"]), _german(e)) for e in errors] or [(("body",), "Ungültige Daten")]
        )
    party = await _party(session, party_id)
    contact = await _contact(session, party, mail_in.contact_id)
    errors: list = []
    to = _emails(mail_in.to, "to", errors)
    cc = _emails(mail_in.cc, "cc", errors)
    if mail_in.purpose not in PURPOSES or mail_in.purpose == "system":
        errors.append((("body", "purpose"), "Unbekanntes Mailkonto"))

    limit = settings.mail_attachments_max_mb * 1024 * 1024
    uploads: list[tuple[str, str | None, bytes]] = []
    total = 0
    for i, f in enumerate(files):
        name = f.filename or "datei"
        if blocked(name):
            errors.append((("body", "files", i), f"Dateityp nicht erlaubt: {name}"))
            continue
        content = await f.read(limit - total + 1)
        total += len(content)
        if total > limit:
            errors.append(
                (
                    ("body", "files"),
                    f"Anhänge zusammen höchstens {settings.mail_attachments_max_mb} MB",
                )
            )
            break
        uploads.append((name, f.content_type, content))
    raise_errors(errors)

    bcc = (
        [auth.email]
        if mail_in.bcc_me and auth.email.lower() not in (a.lower() for a in to + cc)
        else []
    )
    mail = await enqueue(
        session,
        tenant_id=auth.tenant_id,
        purpose=mail_in.purpose,
        kind="external",
        to=to,
        cc=cc,
        bcc=bcc,
        subject=" ".join(mail_in.subject.split()),
        body=mail_in.body.strip(),
        party_id=party.id,
        created_by=auth.user_id,
    )
    mail.contact_id = contact.id if contact else None
    for pos, (name, ctype, content) in enumerate(uploads):
        stored = await save_file(
            session,
            settings,
            purpose="mail_attachment",
            filename=name,
            content_type=ctype,
            data=content,
            created_by=auth.user_id,
        )
        session.add(MailAttachment(mail_id=mail.id, file_id=stored.id, position=pos))
    record(
        session,
        tenant_id=auth.tenant_id,
        category="data",
        action="party.mail_sent",
        summary=f"E-Mail „{mail.subject}“ an {', '.join(to)}"
        + (f" mit {len(uploads)} Anhang/Anhängen" if uploads else ""),
        entity_type="party",
        entity_id=party.id,
    )
    await session.commit()
    return await get_party_mail(party.id, mail.id, session)


def _german(e: dict) -> str:
    """Pydantic-Meldungen für dieses Formular auf Deutsch."""
    field = e["loc"][0] if e["loc"] else ""
    kind = e.get("type", "")
    if field == "to" and kind == "too_short":
        return "Mindestens einen Empfänger angeben"
    if kind in ("too_long",) and field in ("to", "cc"):
        return "Höchstens 20 Empfänger"
    if field == "subject":
        return "Betreff fehlt" if kind == "string_too_short" else "Betreff zu lang"
    if field == "body":
        return "Text fehlt" if kind == "string_too_short" else "Text zu lang"
    return "Ungültige Angabe"
