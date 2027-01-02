"""Mailversand: einreihen (Postausgang), senden über SMTP, Worker, Aufräumen.

Aufrufer (Kern und Module) reihen nur ein: `enqueue()` bzw. `send_template()`. Gesendet
wird vom Worker (`auvo-erp worker`), mit Wiederholungen bei vorübergehenden Fehlern.
"""

import asyncio
import logging
import ssl
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from zoneinfo import ZoneInfo

import aiosmtplib
from fastapi import HTTPException, status
from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..crypto import decrypt, encrypt
from ..files.models import StoredFile
from ..files.service import read_file
from ..tenants.models import Tenant
from ..tenants.service import set_tenant_now
from .models import MailAccount, MailAttachment, MailTemplate, OutboxMail
from .templates import TEMPLATES, render, text_to_html, with_signature

log = logging.getLogger("auvo_erp.mail")
TZ_BERLIN = ZoneInfo("Europe/Berlin")

FALLBACK_PURPOSE = "general"
LEASE = timedelta(minutes=5)  # so lange gehört eine Mail beim Senden einem Worker
BACKOFF_MINUTES = (1, 5, 15, 60)
BATCH = 20


def now() -> datetime:
    return datetime.now(UTC)


# ---------- Konten ----------


def encrypt_password(settings: Settings, password: str) -> str:
    return encrypt(settings, "mail-password", password)


def decrypt_password(settings: Settings, encrypted: str) -> str:
    return decrypt(
        settings,
        "mail-password",
        encrypted,
        "Passwort des Mailkontos nicht lesbar (Schlüssel geändert?). Bitte neu eingeben.",
    )


async def account_for(session: AsyncSession, purpose: str) -> MailAccount | None:
    """Aktives Konto für den Zweck, sonst das allgemeine Konto (im aktuellen Mandanten)."""
    rows = (
        await session.scalars(
            select(MailAccount).where(
                MailAccount.purpose.in_([purpose, FALLBACK_PURPOSE]),
                MailAccount.is_active.is_(True),
            )
        )
    ).all()
    by_purpose = {a.purpose: a for a in rows}
    return by_purpose.get(purpose) or by_purpose.get(FALLBACK_PURPOSE)


class MailNotConfigured(HTTPException):
    def __init__(self, purpose: str) -> None:
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Kein E-Mail-Konto für „{purpose}“ und kein allgemeines Konto eingerichtet",
        )


# ---------- Einreihen ----------


async def enqueue(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    purpose: str,
    kind: str,
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Iterable[str] = (),
    bcc: Iterable[str] = (),
    template_key: str | None = None,
    party_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    created_by: uuid.UUID | None = None,
    category: str = "transactional",
    send_after: datetime | None = None,
) -> OutboxMail:
    """Mail in den Postausgang legen (ohne Commit). Wirft MailNotConfigured ohne Konto.

    Die Signatur des Kontos wird angehängt; Text und HTML werden jetzt festgehalten,
    damit das Archiv genau zeigt, was gesendet wurde.
    """
    await set_tenant_now(session, tenant_id)
    account = await account_for(session, purpose)
    if account is None:
        raise MailNotConfigured(purpose)
    text = with_signature(body, account.signature)
    mail = OutboxMail(
        purpose=purpose,
        kind=kind,
        category=category,
        account_id=account.id,
        from_address=account.from_address,
        to_addrs=list(to),
        cc_addrs=list(cc),
        bcc_addrs=list(bcc),
        subject=subject,
        body_text=text,
        body_html=text_to_html(text),
        template_key=template_key,
        party_id=party_id,
        user_id=user_id,
        created_by=created_by,
        send_after=send_after or now(),
    )
    session.add(mail)
    await session.flush()
    return mail


async def effective_template(session: AsyncSession, key: str) -> tuple[str, str, bool]:
    """(Betreff, Text, angepasst?) einer Vorlage im aktuellen Mandanten."""
    t = TEMPLATES[key]
    own = await session.scalar(select(MailTemplate).where(MailTemplate.key == key))
    if own is not None:
        return own.subject, own.body, True
    return t.subject, t.body, False


async def send_template(
    session: AsyncSession,
    settings: Settings,
    *,
    tenant_id: uuid.UUID,
    key: str,
    to: str | Sequence[str],
    values: dict,
    user_id: uuid.UUID | None = None,
    party_id: uuid.UUID | None = None,
    created_by: uuid.UUID | None = None,
) -> OutboxMail | None:
    """Vorlage rendern und einreihen. None, wenn kein Mailkonto eingerichtet ist."""
    t = TEMPLATES[key]
    await set_tenant_now(session, tenant_id)
    if await account_for(session, t.purpose) is None:
        return None
    tenant = await session.get(Tenant, tenant_id)
    subject, body, _ = await effective_template(session, key)
    context = {k: "" for k in t.variables} | {
        "tenant_name": tenant.name if tenant else "",
        "public_url": settings.public_url,
    }
    try:
        subject, text = render(subject, body, context | values)
    except Exception:
        # Eine kaputte eigene Vorlage darf den Versand nicht verhindern
        log.exception("Vorlage %s fehlerhaft, Standardtext wird verwendet", key)
        subject, text = render(t.subject, t.body, context | values)
    return await enqueue(
        session,
        tenant_id=tenant_id,
        purpose=t.purpose,
        kind=t.kind,
        to=[to] if isinstance(to, str) else to,
        subject=subject,
        body=text,
        template_key=key,
        user_id=user_id,
        party_id=party_id,
        created_by=created_by,
    )


# ---------- Senden ----------


def tls_context() -> ssl.SSLContext:
    """TLS mit Zertifikatsprüfung (Tests ersetzen das für ihren eigenen Testserver)."""
    return ssl.create_default_context()


Attachment = tuple[str, str, bytes]  # Dateiname, Inhaltstyp, Inhalt


def build_message(
    mail: OutboxMail, account: MailAccount, attachments: Sequence[Attachment] = ()
) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((account.from_name, account.from_address))
    msg["To"] = ", ".join(mail.to_addrs)
    if mail.cc_addrs:
        msg["Cc"] = ", ".join(mail.cc_addrs)
    if account.reply_to:
        msg["Reply-To"] = account.reply_to
    msg["Subject"] = mail.subject
    msg["Date"] = formatdate(localtime=True)
    domain = account.from_address.rpartition("@")[2] or None
    msg["Message-ID"] = mail.message_id or make_msgid(domain=domain)
    msg["Auto-Submitted"] = "auto-generated" if mail.kind == "internal" else "no"
    msg.set_content(mail.body_text)
    if mail.body_html:
        msg.add_alternative(mail.body_html, subtype="html")
    for filename, content_type, data in attachments:
        maintype, _, subtype = content_type.partition("/")
        if not subtype or maintype == "multipart":
            maintype, subtype = "application", "octet-stream"
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return msg


async def load_attachments(
    session: AsyncSession, settings: Settings, mail_id: uuid.UUID
) -> list[Attachment]:
    rows = await session.scalars(
        select(StoredFile)
        .join(MailAttachment, MailAttachment.file_id == StoredFile.id)
        .where(MailAttachment.mail_id == mail_id)
        .order_by(MailAttachment.position)
    )
    return [(f.filename, f.content_type, await read_file(session, settings, f)) for f in rows.all()]


async def smtp_send(
    settings: Settings, account: MailAccount, msg: EmailMessage, recipients: Sequence[str]
) -> None:
    if settings.demo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Mit den Beispieldaten werden keine Mails versendet",
        )
    password = (
        decrypt_password(settings, account.password_encrypted)
        if account.password_encrypted
        else None
    )
    await aiosmtplib.send(
        msg,
        sender=account.from_address,
        recipients=list(recipients),
        hostname=account.host,
        port=account.port,
        username=account.username or None,
        password=password,
        use_tls=account.security == "ssl",
        start_tls=account.security == "starttls",
        tls_context=tls_context(),
        timeout=30,
    )


def is_permanent(exc: Exception) -> bool:
    """5xx-Antworten des Servers (z. B. Empfänger unbekannt) lohnen keinen neuen Versuch."""
    if isinstance(exc, aiosmtplib.SMTPRecipientsRefused):
        return True
    code = getattr(exc, "code", None)
    return isinstance(code, int) and 500 <= code < 600


def describe(exc: Exception) -> str:
    if isinstance(exc, aiosmtplib.SMTPAuthenticationError):
        return f"Anmeldung am Mailserver abgelehnt ({exc.code}): {exc.message}"
    if isinstance(exc, aiosmtplib.SMTPRecipientsRefused):
        return "Empfänger abgelehnt: " + ", ".join(r.recipient for r in exc.recipients)
    if isinstance(exc, aiosmtplib.SMTPResponseException):
        return f"Mailserver meldet {exc.code}: {exc.message}"
    if isinstance(exc, aiosmtplib.SMTPConnectError | aiosmtplib.SMTPConnectTimeoutError):
        return f"Mailserver nicht erreichbar: {exc}"
    if isinstance(exc, ssl.SSLError | aiosmtplib.SMTPException):
        return f"Verbindung zum Mailserver fehlgeschlagen: {exc}"
    return f"{type(exc).__name__}: {exc}"


async def _claim(session: AsyncSession) -> list[uuid.UUID]:
    t = now()
    due = (
        select(OutboxMail.id)
        .where(
            or_(
                and_(OutboxMail.status == "queued", OutboxMail.send_after <= t),
                # hängengebliebene Sendungen (Worker abgestürzt) erneut aufnehmen
                and_(OutboxMail.status == "sending", OutboxMail.locked_until < t),
            )
        )
        .order_by(OutboxMail.send_after)
        .limit(BATCH)
        .with_for_update(skip_locked=True)
    )
    ids = (
        await session.scalars(
            update(OutboxMail)
            .where(OutboxMail.id.in_(due))
            .values(status="sending", locked_until=t + LEASE, attempts=OutboxMail.attempts + 1)
            .returning(OutboxMail.id)
        )
    ).all()
    await session.commit()
    return list(ids)


async def deliver(session: AsyncSession, settings: Settings, mail: OutboxMail) -> None:
    """Eine beanspruchte Mail senden und das Ergebnis festhalten (mit Commit)."""
    account = await session.get(MailAccount, mail.account_id) if mail.account_id else None
    if account is None or not account.is_active:
        account = await account_for(session, mail.purpose)
    try:
        if account is None:
            raise MailNotConfigured(mail.purpose)
        msg = build_message(mail, account, await load_attachments(session, settings, mail.id))
        await smtp_send(settings, account, msg, [*mail.to_addrs, *mail.cc_addrs, *mail.bcc_addrs])
    except Exception as exc:  # noqa: BLE001 – jeder Fehler wird am Datensatz festgehalten
        permanent = isinstance(exc, HTTPException) or is_permanent(exc)
        mail.last_error = exc.detail if isinstance(exc, HTTPException) else describe(exc)
        mail.locked_until = None
        if permanent or mail.attempts >= settings.mail_max_attempts:
            mail.status = "failed"
        else:
            mail.status = "queued"
            wait = BACKOFF_MINUTES[min(mail.attempts - 1, len(BACKOFF_MINUTES) - 1)]
            mail.send_after = now() + timedelta(minutes=wait)
        log.warning("Mail %s: %s", mail.id, mail.last_error)
    else:
        mail.status = "sent"
        mail.sent_at = now()
        mail.message_id = msg["Message-ID"]
        mail.from_address = account.from_address
        mail.account_id = account.id
        mail.locked_until = None
        mail.last_error = None
    await session.commit()


async def process_once(sessionmaker: async_sessionmaker, settings: Settings) -> int:
    """Fällige Mails aller Mandanten senden. Liefert die Anzahl der Sendeversuche."""
    async with sessionmaker() as session:
        tenants = (
            await session.scalars(select(Tenant.id).where(Tenant.archived_at.is_(None)))
        ).all()
    count = 0
    for tenant_id in tenants:
        async with sessionmaker() as session:
            session.info["tenant_id"] = tenant_id
            ids = await _claim(session)
            for mail_id in ids:
                mail = await session.get(OutboxMail, mail_id)
                if mail is not None:
                    await deliver(session, settings, mail)
                    count += 1
    return count


async def run_worker(
    sessionmaker: async_sessionmaker, settings: Settings, stop: asyncio.Event
) -> None:
    """Postausgang abarbeiten, bis `stop` gesetzt wird. Fehler stoppen den Worker nicht."""
    log.info("Worker gestartet (Abstand %s s)", settings.worker_poll_seconds)
    while not stop.is_set():
        try:
            sent = await process_once(sessionmaker, settings)
        except Exception:  # noqa: BLE001
            log.exception("Fehler im Worker")
            sent = 0
        if sent:
            continue  # direkt weiter, falls noch mehr wartet
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_seconds)
        except TimeoutError:
            pass
    log.info("Worker beendet")


# ---------- Aufbewahrung ----------


async def purge(
    sessionmaker: async_sessionmaker, *, external_years: int, internal_months: int
) -> int:
    """Erledigte Mails nach Ablauf der Fristen löschen (alle Mandanten), samt Anhängen.

    Extern (Geschäftsbriefe): Die Frist beginnt mit dem Ende des Kalenderjahres, in dem die
    Mail entstand (§ 147 Abs. 4 AO); gelöscht wird also, was vor dem 1.1. des Jahres
    (heute − Frist) entstand. Intern: einfach ab Erstellung.
    """
    from ..privacy.service import letter_years

    t = now()
    year = t.astimezone(TZ_BERLIN).year
    internal_limit = t - timedelta(days=round(internal_months * 30.44))
    async with sessionmaker() as session:
        tenants = (await session.scalars(select(Tenant.id))).all()
    total = 0
    for tenant_id in tenants:
        async with sessionmaker() as session:
            session.info["tenant_id"] = tenant_id
            years = await letter_years(session, external_years)
            external_limit = datetime(year - years, 1, 1, tzinfo=TZ_BERLIN)
            result = await session.execute(
                delete(OutboxMail).where(
                    OutboxMail.status.in_(["sent", "failed", "cancelled"]),
                    or_(
                        and_(OutboxMail.kind == "external", OutboxMail.created_at < external_limit),
                        and_(OutboxMail.kind == "internal", OutboxMail.created_at < internal_limit),
                    ),
                )
            )
            # Dateien, die zu keiner Mail mehr gehören
            await session.execute(
                delete(StoredFile).where(
                    StoredFile.purpose == "mail_attachment",
                    ~select(MailAttachment.id)
                    .where(MailAttachment.file_id == StoredFile.id)
                    .exists(),
                )
            )
            await session.commit()
            total += result.rowcount or 0
    return total
