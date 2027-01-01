"""Mails an eigene Benutzer: Einladung, neues Passwort, Sicherheitshinweise."""

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from .models import OutboxMail
from .service import send_template

# Bis es Einstellungen je Mandant gibt (Zeitzone, Formate)
TZ = ZoneInfo("Europe/Berlin")


def format_dt(dt: datetime) -> str:
    return dt.astimezone(TZ).strftime("%d.%m.%Y, %H:%M Uhr")


def link_url(settings: Settings, path: str) -> str:
    return settings.public_url.rstrip("/") + path


async def send_link_mail(
    session: AsyncSession,
    settings: Settings,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    email: str,
    user_name: str,
    purpose: str,
    path: str,
    expires: datetime,
    inviter_name: str = "",
    created_by: uuid.UUID | None = None,
) -> OutboxMail | None:
    """Einladung bzw. Link für ein neues Passwort einreihen. None ohne Mailkonto."""
    key = "user_invite" if purpose == "activation" else "password_reset"
    values = {
        "user_name": user_name,
        "link": link_url(settings, path),
        "valid_until": format_dt(expires),
    }
    if key == "user_invite":
        values["inviter_name"] = inviter_name or "Die Verwaltung"
    return await send_template(
        session,
        settings,
        tenant_id=tenant_id,
        key=key,
        to=email,
        values=values,
        user_id=user_id,
        created_by=created_by,
    )


async def send_tenant_invite(
    session: AsyncSession,
    settings: Settings,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    email: str,
    user_name: str,
    inviter_name: str,
    expires: datetime,
    created_by: uuid.UUID | None = None,
) -> OutboxMail | None:
    """Einladung eines bestehenden Kontos in einen weiteren Mandanten."""
    return await send_template(
        session,
        settings,
        tenant_id=tenant_id,
        key="tenant_invite",
        to=email,
        values={
            "user_name": user_name,
            "inviter_name": inviter_name,
            "link": link_url(settings, "/konto"),
            "valid_until": format_dt(expires),
        },
        user_id=user_id,
        created_by=created_by,
    )


async def notify_security(
    session: AsyncSession,
    settings: Settings,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    email: str,
    user_name: str,
    change: str,
    details: str = "",
    at: datetime,
    created_by: uuid.UUID | None = None,
) -> OutboxMail | None:
    """Sicherheitshinweis an den Benutzer (ohne Mailkonto: still übersprungen)."""
    return await send_template(
        session,
        settings,
        tenant_id=tenant_id,
        key="notice_security",
        to=email,
        values={
            "user_name": user_name,
            "change": change,
            "details": details,
            "time": format_dt(at),
        },
        user_id=user_id,
        created_by=created_by,
    )
