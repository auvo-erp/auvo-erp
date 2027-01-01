"""Anmeldung, Sitzungen und Einmal-Links."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..crypto import decrypt, encrypt
from ..tenants.models import Tenant
from .models import AuthSession, Membership, User, UserToken
from .passwords import hash_password, needs_rehash, verify_password
from .throttle import Throttle

COOKIE_NAME = "auvo_session"
DEVICE_COOKIE = "auvo_device"
# Höchstens so viele Fehlversuche je IP-Adresse im Zeitfenster (Schutz gegen Durchprobieren
# vieler Konten). Je Konto gilt zusätzlich die Sperre über `failed_logins` in der Datenbank.
IP_MAX_FAILURES = 20
IP_WINDOW_SECONDS = 15 * 60
FORGOT_MAX_PER_IP = 5
# last_seen_at nur in diesem Abstand schreiben, nicht bei jeder Anfrage
LAST_SEEN_INTERVAL = timedelta(minutes=5)

_ip_failures = Throttle(IP_MAX_FAILURES, IP_WINDOW_SECONDS)
_forgot_requests = Throttle(FORGOT_MAX_PER_IP, IP_WINDOW_SECONDS)
# Falsche Passwörter in „Mein Konto“ je Benutzer: eine übernommene Sitzung darf das Passwort
# nicht durchprobieren
_own_password_failures = Throttle(5, IP_WINDOW_SECONDS)


# Fehlversuche von einem bekannten Gerät, getrennt von der Sperre des Kontos
_device_failures = Throttle(5, IP_WINDOW_SECONDS)


def now() -> datetime:
    return datetime.now(UTC)


def activation_path(token: str) -> str:
    """Pfad des Einmal-Links. Token im Fragment: der Browser sendet es nie an den Server."""
    return f"/aktivieren#{token}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> tuple[str, str]:
    """Zufälliges Token und sein Hash."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def normalize_email(email: str) -> str:
    return email.strip().lower()


class LoginError(Exception):
    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.message = message
        self.status = status


# Gleiche Antwort für unbekannte E-Mail, falsches Passwort und gesperrtes Konto, damit sich
# nicht erkennen lässt, ob es ein Konto gibt
GENERIC_LOGIN_ERROR = (
    "E-Mail oder Passwort falsch. Nach mehreren Fehlversuchen ist die Anmeldung "
    "für einige Minuten gesperrt."
)


def ip_blocked(ip: str | None) -> bool:
    return bool(ip) and _ip_failures.blocked(ip)


def ip_failed(ip: str | None) -> None:
    if ip:
        _ip_failures.hit(ip)


def forgot_throttled(ip: str | None) -> bool:
    """Höchstens 5 Anfragen „Passwort vergessen“ je IP in 15 Minuten (je Konto zusätzlich
    höchstens eine Mail in 5 Minuten, siehe `password_forgot`)."""
    key = ip or "?"
    if _forgot_requests.blocked(key):
        return True
    _forgot_requests.hit(key)
    return False


def reset_ip_failures() -> None:
    """Für Tests."""
    _ip_failures.clear()
    _forgot_requests.clear()
    _own_password_failures.clear()
    _device_failures.clear()


def check_own_password(user: User, password: str) -> str | None:
    """Passwort des angemeldeten Benutzers prüfen; Fehlertext oder None. Höchstens 5 falsche
    in 15 Minuten, danach wird auch das richtige abgelehnt."""
    key = str(user.id)
    if _own_password_failures.blocked(key):
        return "Zu viele falsche Eingaben. Bitte in 15 Minuten erneut versuchen."
    if verify_password(user.password_hash, password):
        return None
    _own_password_failures.hit(key)
    return "Passwort ist falsch"


def device_cookie(settings: Settings, user_id: uuid.UUID) -> str | None:
    """Kennzeichen für ein Gerät, auf dem sich der Benutzer vollständig angemeldet hat.
    None ohne AUVO_SECRET_KEY."""
    if settings.secret_key is None:
        return None
    return encrypt(settings, "login-device", f"{user_id}:{secrets.token_hex(16)}")


def known_device(settings: Settings, cookie: str | None, user_id: uuid.UUID) -> str | None:
    """Kennung des Geräts, wenn das Kennzeichen echt ist und zu diesem Benutzer gehört."""
    if not cookie or settings.secret_key is None:
        return None
    try:
        value = decrypt(settings, "login-device", cookie, "")
    except HTTPException:
        return None
    return value if value.startswith(f"{user_id}:") else None


async def authenticate(
    session: AsyncSession,
    settings: Settings,
    email: str,
    password: str,
    ip: str | None,
    device: str | None = None,
) -> User:
    """Prüft E-Mail und Passwort. Fehler sagen nicht, ob es die E-Mail gibt.

    `device`: Cookie eines bekannten Geräts. Dort zählt die Sperre des Kontos nicht, sondern eine
    eigene je Gerät: Sonst könnte jeder, der die E-Mail-Adresse kennt, den Benutzer mit falschen
    Passwörtern dauerhaft aussperren.
    """
    if ip_blocked(ip):
        raise LoginError("Zu viele Fehlversuche. Bitte später erneut versuchen.", 429)

    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    t = now()
    # Passwort immer prüfen, auch bei gesperrtem Konto: gleiche Antwortzeit wie sonst
    ok = verify_password(user.password_hash if user else None, password)
    known = known_device(settings, device, user.id) if user else None
    locked = bool(user and user.locked_until and user.locked_until > t)
    if _device_failures.blocked(known) if known else locked:
        ip_failed(ip)
        raise LoginError(GENERIC_LOGIN_ERROR)

    if not ok or user is None or not user.is_active:
        ip_failed(ip)
        if known:
            _device_failures.hit(known)
        elif user is not None:
            user.failed_logins += 1
            over = user.failed_logins - settings.login_max_failures
            if over >= 0:
                # 1, 2, 4, 8 … höchstens 60 Minuten
                user.locked_until = t + timedelta(minutes=min(60, 2**over))
            await session.commit()
        raise LoginError(GENERIC_LOGIN_ERROR)

    if not locked:  # eine laufende Sperre gilt für fremde Geräte weiter
        user.failed_logins = 0
        user.locked_until = None
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


async def user_tenants(session: AsyncSession, user_id: uuid.UUID) -> list[Tenant]:
    """Aktive Mandanten, zu denen der Benutzer Zugang hat."""
    return list(
        await session.scalars(
            select(Tenant)
            .join(Membership, Membership.tenant_id == Tenant.id)
            .where(
                Membership.user_id == user_id,
                Membership.is_active.is_(True),
                Membership.accepted_at.is_not(None),
                Tenant.archived_at.is_(None),
            )
            .order_by(Tenant.name)
        )
    )


async def start_session(
    session: AsyncSession,
    settings: Settings,
    user: User,
    tenant_id: uuid.UUID,
    *,
    remember: bool,
    ip: str | None,
    user_agent: str | None,
    mfa_passed: bool = True,
) -> str:
    """Neue Sitzung anlegen (ohne Commit). Liefert das Token für das Cookie."""
    token, token_hash = new_token()
    t = now()
    session.add(
        AuthSession(
            token_hash=token_hash,
            user_id=user.id,
            tenant_id=tenant_id,
            remember=remember,
            mfa_passed=mfa_passed,
            ip=ip,
            user_agent=(user_agent or "")[:300] or None,
            created_at=t,
            last_seen_at=t,
            expires_at=t + timedelta(days=settings.session_max_days),
        )
    )
    user.last_login_at = t
    user.last_tenant_id = tenant_id
    return token


@dataclass
class Resolved:
    auth_session: AuthSession
    user: User


async def resolve_session(session: AsyncSession, settings: Settings, token: str) -> Resolved | None:
    """Gültige Sitzung zum Token, sonst None. Aktualisiert last_seen_at."""
    row = (
        await session.execute(
            select(
                AuthSession,
                User,
                Membership.is_active & Membership.accepted_at.is_not(None),
                Tenant.archived_at,
            )
            .join(User, User.id == AuthSession.user_id)
            .join(
                Membership,
                (Membership.user_id == AuthSession.user_id)
                & (Membership.tenant_id == AuthSession.tenant_id),
            )
            .join(Tenant, Tenant.id == AuthSession.tenant_id)
            .where(AuthSession.token_hash == hash_token(token))
        )
    ).first()
    if row is None:
        return None
    s, user, member_active, tenant_archived = row
    t = now()
    idle_limit = t - timedelta(hours=settings.session_idle_hours)
    if (
        s.revoked_at is not None
        or s.expires_at <= t
        or (not s.remember and s.last_seen_at <= idle_limit)
        or not user.is_active
        or not member_active
        or tenant_archived is not None
    ):
        return None
    if t - s.last_seen_at > LAST_SEEN_INTERVAL:
        s.last_seen_at = t
        await session.commit()
    return Resolved(s, user)


async def revoke_sessions(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    except_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
) -> int:
    """Sitzungen eines Benutzers beenden (ohne Commit)."""
    stmt = update(AuthSession).where(
        AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)
    )
    if except_id is not None:
        stmt = stmt.where(AuthSession.id != except_id)
    if tenant_id is not None:
        stmt = stmt.where(AuthSession.tenant_id == tenant_id)
    result = await session.execute(stmt.values(revoked_at=now()))
    return result.rowcount


async def issue_user_token(
    session: AsyncSession,
    settings: Settings,
    user_id: uuid.UUID,
    purpose: str,
    created_by: uuid.UUID | None,
) -> tuple[str, datetime]:
    """Einmal-Link erzeugen (ohne Commit); ältere offene Links desselben Zwecks verfallen.

    Liefert Token und Ablaufzeitpunkt.
    """
    t = now()
    await session.execute(
        update(UserToken)
        .where(
            UserToken.user_id == user_id,
            UserToken.purpose == purpose,
            UserToken.used_at.is_(None),
            UserToken.expires_at > t,
        )
        .values(expires_at=t)
    )
    token, token_hash = new_token()
    if purpose == "password_reset":
        expires = t + timedelta(minutes=settings.password_reset_minutes)
    else:
        expires = t + timedelta(days=settings.invite_valid_days)
    session.add(
        UserToken(
            token_hash=token_hash,
            user_id=user_id,
            purpose=purpose,
            created_by=created_by,
            created_at=t,
            expires_at=expires,
        )
    )
    return token, expires


async def expire_user_tokens(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Alle offenen Einmal-Links verfallen lassen (ohne Commit), z. B. nach einem neuen
    Passwort oder einer neuen E-Mail-Adresse."""
    t = now()
    await session.execute(
        update(UserToken)
        .where(UserToken.user_id == user_id, UserToken.used_at.is_(None), UserToken.expires_at > t)
        .values(expires_at=t)
    )


async def find_user_token(session: AsyncSession, token: str) -> tuple[UserToken, User] | None:
    """Gültiger, unbenutzter Einmal-Link."""
    row = (
        await session.execute(
            select(UserToken, User)
            .join(User, User.id == UserToken.user_id)
            .where(UserToken.token_hash == hash_token(token))
        )
    ).first()
    if row is None:
        return None
    ut, user = row
    if ut.used_at is not None or ut.expires_at <= now() or not user.is_active:
        return None
    return ut, user


def set_password(user: User, password: str) -> None:
    user.password_hash = hash_password(password)
    user.password_changed_at = now()
    user.failed_logins = 0
    user.locked_until = None
