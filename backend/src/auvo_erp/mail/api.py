"""Mail verwalten: /api/mail (Konten, Vorlagen, Postausgang). Recht mail.manage."""

import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..access.deps import require
from ..audit.service import record
from ..auth.deps import Auth
from ..deps import Session
from ..fields.validation import raise_errors
from .customer import VARIABLES as CUSTOMER_VARIABLES
from .customer import check_template as check_customer
from .customer import render_customer, sample_values
from .models import CustomerTemplate, MailAccount, MailTemplate, OutboxMail
from .schemas import (
    PURPOSES,
    CustomerTemplateIn,
    CustomerTemplateOut,
    CustomerTemplatePreviewIn,
    MailAccountIn,
    MailAccountOut,
    MailAccountPatch,
    OutboxDetail,
    OutboxItem,
    OutboxList,
    PreviewOut,
    PurposeOut,
    TemplateIn,
    TemplateOut,
    TestMailIn,
)
from .service import (
    build_message,
    describe,
    effective_template,
    encrypt_password,
    now,
    smtp_send,
)
from .templates import TEMPLATES, check, render, text_to_html, with_signature

router = APIRouter(prefix="/mail", tags=["E-Mail"], dependencies=[require("mail.manage")])


def _field_errors(errors: dict[str, str]) -> HTTPException:
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        [{"type": "value_error", "loc": ["body", k], "msg": v} for k, v in errors.items()],
    )


def _event(session: AsyncSession, auth, action: str, summary: str, etype: str, eid, changes=None):
    record(
        session,
        tenant_id=auth.tenant_id,
        category="access",
        action=action,
        summary=summary,
        entity_type=etype,
        entity_id=eid,
        changes=changes,
    )


# ---------- Konten ----------


def _account_out(a: MailAccount) -> MailAccountOut:
    return MailAccountOut.model_validate(
        {
            **{c: getattr(a, c) for c in MailAccountOut.model_fields if c != "has_password"},
            "has_password": a.password_encrypted is not None,
        }
    )


async def _load_account(session: AsyncSession, account_id: uuid.UUID) -> MailAccount:
    a = await session.get(MailAccount, account_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mailkonto nicht gefunden")
    return a


@router.get("/purposes", response_model=list[PurposeOut])
async def purposes() -> list[PurposeOut]:
    return [PurposeOut(key=k, label=v) for k, v in PURPOSES.items()]


@router.get("/accounts", response_model=list[MailAccountOut])
async def list_accounts(session: Session) -> list[MailAccountOut]:
    order = list(PURPOSES)
    rows = (await session.scalars(select(MailAccount))).all()
    rows = sorted(rows, key=lambda a: order.index(a.purpose) if a.purpose in order else 99)
    return [_account_out(a) for a in rows]


@router.post("/accounts", response_model=MailAccountOut, status_code=status.HTTP_201_CREATED)
async def create_account(
    data: MailAccountIn, request: Request, session: Session, auth: Auth
) -> MailAccountOut:
    values = data.model_dump(exclude={"password"})
    a = MailAccount(**values)
    if data.password:
        a.password_encrypted = encrypt_password(request.app.state.settings, data.password)
    session.add(a)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Für diesen Zweck gibt es schon ein Mailkonto"
        ) from exc
    _event(
        session,
        auth,
        "mail.account_created",
        f"Mailkonto „{PURPOSES[a.purpose]}“ ({a.from_address}) angelegt",
        "mail_account",
        a.id,
    )
    await session.commit()
    await session.refresh(a)
    return _account_out(a)


@router.get("/accounts/{account_id}", response_model=MailAccountOut)
async def get_account(account_id: uuid.UUID, session: Session) -> MailAccountOut:
    return _account_out(await _load_account(session, account_id))


@router.patch("/accounts/{account_id}", response_model=MailAccountOut)
async def update_account(
    account_id: uuid.UUID, data: MailAccountPatch, request: Request, session: Session, auth: Auth
) -> MailAccountOut:
    a = await _load_account(session, account_id)
    changes = data.model_dump(exclude_unset=True)
    if (
        a.password_encrypted is not None
        and "password" not in changes
        and any(
            changes.get(k) is not None and changes[k] != getattr(a, k)
            for k in ("host", "port", "security")
        )
    ):
        # sonst ginge das gespeicherte Passwort beim nächsten Versand an den neuen Server
        raise_errors([(("body", "password"), "Server geändert: Bitte das Passwort neu eingeben")])
    diff: dict[str, list] = {}
    if "password" in changes:
        pw = changes.pop("password")
        a.password_encrypted = encrypt_password(request.app.state.settings, pw) if pw else None
        diff["Passwort"] = ["…", "geändert" if pw else "entfernt"]
    for key, value in changes.items():
        if value is None and key in {"host", "port", "security", "from_name", "from_address"}:
            continue
        if getattr(a, key) != value:
            diff[key] = [getattr(a, key), value]
            setattr(a, key, value)
    if diff:
        _event(
            session,
            auth,
            "mail.account_updated",
            f"Mailkonto „{PURPOSES.get(a.purpose, a.purpose)}“ geändert",
            "mail_account",
            a.id,
            diff,
        )
    await session.commit()
    await session.refresh(a)
    return _account_out(a)


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(account_id: uuid.UUID, session: Session, auth: Auth) -> Response:
    a = await _load_account(session, account_id)
    _event(
        session,
        auth,
        "mail.account_deleted",
        f"Mailkonto „{PURPOSES.get(a.purpose, a.purpose)}“ ({a.from_address}) gelöscht",
        "mail_account",
        a.id,
    )
    await session.delete(a)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/accounts/{account_id}/test", status_code=status.HTTP_204_NO_CONTENT)
async def test_account(
    account_id: uuid.UUID, data: TestMailIn, request: Request, session: Session
) -> None:
    """Testmail sofort senden (nicht über den Postausgang), Fehler direkt melden."""
    a = await _load_account(session, account_id)
    text = with_signature(
        "Hallo,\n\ndas ist eine Testmail von AuVo ERP. Das Mailkonto "
        f"„{PURPOSES.get(a.purpose, a.purpose)}“ funktioniert.",
        a.signature,
    )
    mail = OutboxMail(
        purpose=a.purpose,
        kind="internal",
        to_addrs=[data.to],
        cc_addrs=[],
        subject="Testmail von AuVo ERP",
        body_text=text,
        body_html=text_to_html(text),
    )
    try:
        await smtp_send(request.app.state.settings, a, build_message(mail, a), [data.to])
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, describe(exc)) from exc


# ---------- Vorlagen ----------


async def _template_out(session: AsyncSession, key: str) -> TemplateOut:
    t = TEMPLATES[key]
    subject, body, customized = await effective_template(session, key)
    return TemplateOut(
        key=t.key,
        label=t.label,
        description=t.description,
        purpose=t.purpose,
        kind=t.kind,
        subject=subject,
        body=body,
        customized=customized,
        default_subject=t.subject,
        default_body=t.body,
        variables={**t.variables, "tenant_name": "Name des Mandanten", "public_url": "Adresse"},
    )


def _template_key(key: str) -> str:
    if key not in TEMPLATES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vorlage nicht gefunden")
    return key


@router.get("/templates", response_model=list[TemplateOut])
async def list_templates(session: Session) -> list[TemplateOut]:
    return [await _template_out(session, k) for k in TEMPLATES]


@router.get("/templates/{key}", response_model=TemplateOut)
async def get_template(key: str, session: Session) -> TemplateOut:
    return await _template_out(session, _template_key(key))


@router.put("/templates/{key}", response_model=TemplateOut)
async def save_template(key: str, data: TemplateIn, session: Session, auth: Auth) -> TemplateOut:
    t = TEMPLATES[_template_key(key)]
    if errors := check(t, data.subject, data.body):
        raise _field_errors(errors)
    own = await session.scalar(select(MailTemplate).where(MailTemplate.key == key))
    old = (own.subject, own.body) if own else (t.subject, t.body)
    if own is None:
        session.add(MailTemplate(key=key, subject=data.subject, body=data.body))
    else:
        own.subject, own.body = data.subject, data.body
    diff = {}
    if old[0] != data.subject:
        diff["Betreff"] = [old[0], data.subject]
    if old[1] != data.body:
        diff["Text"] = [old[1], data.body]
    if diff:
        _event(
            session,
            auth,
            "mail.template_updated",
            f"Vorlage „{t.label}“ geändert",
            "mail_template",
            key,
            diff,
        )
    await session.commit()
    return await _template_out(session, key)


@router.delete("/templates/{key}", response_model=TemplateOut)
async def reset_template(key: str, session: Session, auth: Auth) -> TemplateOut:
    """Auf den mitgelieferten Standardtext zurücksetzen."""
    t = TEMPLATES[_template_key(key)]
    own = await session.scalar(select(MailTemplate).where(MailTemplate.key == key))
    if own is not None:
        await session.delete(own)
        _event(
            session,
            auth,
            "mail.template_reset",
            f"Vorlage „{t.label}“ auf Standard zurückgesetzt",
            "mail_template",
            key,
        )
        await session.commit()
    return await _template_out(session, key)


@router.post("/templates/{key}/preview", response_model=PreviewOut)
async def preview_template(
    key: str, data: TemplateIn, request: Request, session: Session
) -> PreviewOut:
    t = TEMPLATES[_template_key(key)]
    if errors := check(t, data.subject, data.body):
        raise _field_errors(errors)
    values = (
        {k: "" for k in t.variables}
        | t.sample
        | {
            "tenant_name": "Muster GmbH",
            "public_url": request.app.state.settings.public_url,
        }
    )
    subject, body = render(data.subject, data.body, values)
    from .service import account_for

    account = await account_for(session, t.purpose)
    body = with_signature(body, account.signature if account else None)
    return PreviewOut(subject=subject, body=body, html=text_to_html(body))


# ---------- Postausgang ----------


@router.get("/outbox", response_model=OutboxList)
async def list_outbox(
    session: Session,
    status_: Literal["queued", "sending", "sent", "failed", "cancelled"] | None = Query(
        default=None, alias="status"
    ),
    kind: Literal["internal", "external"] | None = None,
    q: str | None = Query(default=None, max_length=100),
    party_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> OutboxList:
    stmt = select(OutboxMail)
    if status_:
        stmt = stmt.where(OutboxMail.status == status_)
    if kind:
        stmt = stmt.where(OutboxMail.kind == kind)
    if party_id:
        stmt = stmt.where(OutboxMail.party_id == party_id)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                OutboxMail.subject.ilike(pattern),
                func.array_to_string(OutboxMail.to_addrs, " ").ilike(pattern),
            )
        )
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = await session.scalars(
        stmt.order_by(OutboxMail.created_at.desc()).limit(limit).offset(offset)
    )
    return OutboxList(
        items=[OutboxItem.model_validate(r) for r in rows],
        total=total or 0,
        limit=limit,
        offset=offset,
    )


async def _load_mail(session: AsyncSession, mail_id: uuid.UUID) -> OutboxMail:
    m = await session.get(OutboxMail, mail_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mail nicht gefunden")
    return m


@router.get("/outbox/{mail_id}", response_model=OutboxDetail)
async def get_mail(mail_id: uuid.UUID, session: Session) -> OutboxDetail:
    return OutboxDetail.model_validate(await _load_mail(session, mail_id))


@router.post("/outbox/{mail_id}/retry", response_model=OutboxDetail)
async def retry_mail(mail_id: uuid.UUID, session: Session, auth: Auth) -> OutboxDetail:
    m = await _load_mail(session, mail_id)
    if m.status not in ("failed", "cancelled"):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Nur fehlgeschlagene oder abgebrochene Mails erneut senden"
        )
    m.status, m.attempts, m.send_after, m.last_error = "queued", 0, now(), None
    _event(session, auth, "mail.retry", f"Mail „{m.subject}“ erneut eingereiht", "mail", m.id)
    await session.commit()
    await session.refresh(m)
    return OutboxDetail.model_validate(m)


@router.post("/outbox/{mail_id}/cancel", response_model=OutboxDetail)
async def cancel_mail(mail_id: uuid.UUID, session: Session, auth: Auth) -> OutboxDetail:
    m = await _load_mail(session, mail_id)
    if m.status != "queued":
        raise HTTPException(status.HTTP_409_CONFLICT, "Nur wartende Mails lassen sich abbrechen")
    m.status = "cancelled"
    _event(session, auth, "mail.cancelled", f"Mail „{m.subject}“ abgebrochen", "mail", m.id)
    await session.commit()
    await session.refresh(m)
    return OutboxDetail.model_validate(m)


# ---------- Kundenvorlagen ----------


@router.get("/customer-templates/variables", response_model=dict[str, str])
async def customer_variables() -> dict[str, str]:
    return CUSTOMER_VARIABLES


@router.get("/customer-templates", response_model=list[CustomerTemplateOut])
async def list_customer_templates(
    session: Session, archived: bool = False
) -> list[CustomerTemplateOut]:
    stmt = select(CustomerTemplate).order_by(CustomerTemplate.name)
    if not archived:
        stmt = stmt.where(CustomerTemplate.archived_at.is_(None))
    return [CustomerTemplateOut.model_validate(t) for t in await session.scalars(stmt)]


async def _customer_template(session: AsyncSession, template_id: uuid.UUID) -> CustomerTemplate:
    t = await session.get(CustomerTemplate, template_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vorlage nicht gefunden")
    return t


async def _save_customer(
    session: AsyncSession, auth, t: CustomerTemplate, data: CustomerTemplateIn, created: bool
) -> CustomerTemplateOut:
    if errors := check_customer(data.subject, data.body):
        raise _field_errors(errors)
    diff = {}
    for key, label in (
        ("name", "Name"),
        ("purpose", "Konto"),
        ("subject", "Betreff"),
        ("body", "Text"),
    ):
        if getattr(t, key, None) != getattr(data, key):
            diff[label] = [None if created else getattr(t, key), getattr(data, key)]
            setattr(t, key, getattr(data, key))
    if created:
        session.add(t)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Eine Vorlage mit diesem Namen gibt es schon"
        ) from exc
    if diff:
        _event(
            session,
            auth,
            "mail.customer_template_created" if created else "mail.customer_template_updated",
            f"Kundenvorlage „{t.name}“ " + ("angelegt" if created else "geändert"),
            "mail_customer_template",
            t.id,
            None if created else diff,
        )
    await session.commit()
    await session.refresh(t)
    return CustomerTemplateOut.model_validate(t)


@router.post(
    "/customer-templates", response_model=CustomerTemplateOut, status_code=status.HTTP_201_CREATED
)
async def create_customer_template(
    data: CustomerTemplateIn, session: Session, auth: Auth
) -> CustomerTemplateOut:
    return await _save_customer(session, auth, CustomerTemplate(), data, True)


@router.put("/customer-templates/{template_id}", response_model=CustomerTemplateOut)
async def update_customer_template(
    template_id: uuid.UUID, data: CustomerTemplateIn, session: Session, auth: Auth
) -> CustomerTemplateOut:
    t = await _customer_template(session, template_id)
    return await _save_customer(session, auth, t, data, False)


@router.post("/customer-templates/{template_id}/archive", response_model=CustomerTemplateOut)
async def archive_customer_template(
    template_id: uuid.UUID, session: Session, auth: Auth, restore: bool = False
) -> CustomerTemplateOut:
    """Archivieren statt löschen (bzw. mit restore=true wiederherstellen)."""
    t = await _customer_template(session, template_id)
    t.archived_at = None if restore else now()
    _event(
        session,
        auth,
        "mail.customer_template_" + ("restored" if restore else "archived"),
        f"Kundenvorlage „{t.name}“ " + ("wiederhergestellt" if restore else "archiviert"),
        "mail_customer_template",
        t.id,
    )
    await session.commit()
    await session.refresh(t)
    return CustomerTemplateOut.model_validate(t)


@router.post("/customer-templates/preview", response_model=PreviewOut)
async def preview_customer_template(data: CustomerTemplatePreviewIn) -> PreviewOut:
    if errors := check_customer(data.subject, data.body):
        raise _field_errors(errors)
    subject, body = render_customer(data.subject, data.body, sample_values())
    return PreviewOut(subject=subject, body=body, html=text_to_html(body))
