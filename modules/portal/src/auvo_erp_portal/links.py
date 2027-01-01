"""Links ins Portal: erzeugen, prüfen, zurückziehen, aufräumen.

Ein Token besteht aus der ID des Mandanten und 32 zufälligen Bytes. So findet das Portal den
Mandanten, ohne dass die Tabelle außerhalb der Mandantentrennung liegen müsste. Im Link steht es
hinter dem `#`: Der Browser schickt diesen Teil nicht mit, er landet in keinem Webserver-Log.
"""

import hashlib
import secrets
import uuid
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import UTC, datetime, timedelta

from auvo_erp import core_api
from sqlalchemy import delete, select

from .models import PortalLink
from .settings import PortalSettings

SECRET_BYTES = 32
KEEP_DAYS = 90  # so lange nach Ablauf bleibt sichtbar, an wen ein Link ging


def now() -> datetime:
    return datetime.now(UTC)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(tenant_id: uuid.UUID) -> str:
    return urlsafe_b64encode(tenant_id.bytes + secrets.token_bytes(SECRET_BYTES)).decode()


def tenant_of(token: str) -> uuid.UUID | None:
    """Mandant aus dem Token, None bei falscher Form."""
    try:
        raw = urlsafe_b64decode(token.encode("ascii"))
    except ValueError:  # auch UnicodeEncodeError und binascii.Error
        return None
    return uuid.UUID(bytes=raw[:16]) if len(raw) == 16 + SECRET_BYTES else None


async def create(
    session,
    settings,
    *,
    kind: str,
    target_id: uuid.UUID,
    party_id: uuid.UUID,
    sent_to: str,
) -> str:
    conf = await core_api.module_settings(session, settings, PortalSettings)
    token = new_token(session.info["tenant_id"])
    session.add(
        PortalLink(
            token_hash=token_hash(token),
            kind=kind,
            target_id=target_id,
            party_id=party_id,
            sent_to=sent_to,
            expires_at=now() + timedelta(days=conf.valid_days),
        )
    )
    await session.flush()
    return f"{settings.portal_url.rstrip('/')}/#{token}"


async def find(session, token: str) -> PortalLink | None:
    """Gültiger Link zum Token (die Sitzung ist schon an den Mandanten gebunden)."""
    link = await session.scalar(
        select(PortalLink).where(PortalLink.token_hash == token_hash(token))
    )
    if link is None or link.revoked_at is not None or link.expires_at <= now():
        return None
    if await core_api.party_locked(session, link.party_id):
        return None
    return link


async def purge(session, _settings) -> int:
    edge = now() - timedelta(days=KEEP_DAYS)
    ids = await session.scalars(
        delete(PortalLink).where(PortalLink.expires_at < edge).returning(PortalLink.id)
    )
    return len(ids.all())
