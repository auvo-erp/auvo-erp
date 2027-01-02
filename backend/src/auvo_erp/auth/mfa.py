"""Zwei-Faktor-Anmeldung mit TOTP (RFC 6238) und Wiederherstellungscodes.

Das TOTP-Geheimnis wird mit einem aus AUVO_SECRET_KEY abgeleiteten Schlüssel verschlüsselt
(Fernet). Der QR-Code entsteht auf dem Server (segno), es geht keine Anfrage an Dritte.
"""

import base64
import hashlib
import io
import math
import secrets
import time
import uuid
from datetime import timedelta
from typing import Literal

import pyotp
import segno
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access.registry import ALL, has_permission
from ..config import Settings
from ..crypto import decrypt, encrypt
from .models import RecoveryCode, UserMfa
from .service import now

ISSUER = "AuVo ERP"
STEP_SECONDS = 30
RECOVERY_CODE_COUNT = 10

MfaState = Literal["ok", "pending", "setup"]


def encrypt_secret(settings: Settings, secret: str) -> str:
    return encrypt(settings, "mfa-secret", secret)


def decrypt_secret(settings: Settings, encrypted: str) -> str:
    # Schlüssel ausgetauscht: Einrichtung muss zurückgesetzt werden
    return decrypt(
        settings,
        "mfa-secret",
        encrypted,
        "Zwei-Faktor-Geheimnis nicht lesbar (Schlüssel geändert?). "
        "Bitte die Verwaltung, Zwei-Faktor zurückzusetzen.",
    )


def new_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=ISSUER)


def qr_svg(uri: str) -> str:
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="svg", scale=5, border=2, dark="#000", light="#fff")
    return buf.getvalue().decode()


def check_totp(mfa: UserMfa, secret: str, code: str, at: float | None = None) -> bool:
    """Code prüfen (±1 Zeitschritt). Jeder Zeitschritt wird nur einmal akzeptiert."""
    code = "".join(code.split())
    if not (code.isdigit() and len(code) == 6):
        return False
    totp = pyotp.TOTP(secret)
    current = int((at if at is not None else time.time()) // STEP_SECONDS)
    for step in (current - 1, current, current + 1):
        if mfa.last_step is not None and step <= mfa.last_step:
            continue
        if secrets.compare_digest(totp.at(step * STEP_SECONDS), code):
            mfa.last_step = step
            return True
    return False


def _normalize_recovery(code: str) -> str:
    return "".join(c for c in code.lower() if c.isalnum())


def _hash_recovery(code: str) -> str:
    return hashlib.sha256(_normalize_recovery(code).encode()).hexdigest()


def _new_recovery_code() -> str:
    raw = base64.b32encode(secrets.token_bytes(7)).decode().lower()[:10]
    return f"{raw[:5]}-{raw[5:]}"


async def issue_recovery_codes(session: AsyncSession, user_id: uuid.UUID) -> list[str]:
    """Neue Wiederherstellungscodes (alte werden ungültig). Nur jetzt im Klartext."""
    await session.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user_id))
    codes = [_new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    for c in codes:
        session.add(RecoveryCode(user_id=user_id, code_hash=_hash_recovery(c)))
    return codes


async def use_recovery_code(session: AsyncSession, user_id: uuid.UUID, code: str) -> bool:
    if len(_normalize_recovery(code)) != 10:
        return False
    rc = await session.scalar(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user_id,
            RecoveryCode.code_hash == _hash_recovery(code),
            RecoveryCode.used_at.is_(None),
        )
    )
    if rc is None:
        return False
    rc.used_at = now()
    return True


async def remaining_recovery_codes(session: AsyncSession, user_id: uuid.UUID) -> int:
    rows = await session.scalars(
        select(RecoveryCode.id).where(
            RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None)
        )
    )
    return len(rows.all())


async def get_mfa(session: AsyncSession, user_id: uuid.UUID) -> UserMfa | None:
    return await session.get(UserMfa, user_id)


async def mfa_enabled(session: AsyncSession, user_id: uuid.UUID) -> bool:
    confirmed = await session.scalar(select(UserMfa.confirmed_at).where(UserMfa.user_id == user_id))
    return confirmed is not None


async def verify_second_factor(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, code: str
) -> bool:
    """TOTP-Code oder Wiederherstellungscode prüfen (ohne Commit)."""
    mfa = await get_mfa(session, user_id)
    if mfa is None or mfa.confirmed_at is None:
        return False
    if check_totp(mfa, decrypt_secret(settings, mfa.secret_encrypted), code):
        return True
    return await use_recovery_code(session, user_id, code)


async def locked_mfa(session: AsyncSession, user_id: uuid.UUID) -> UserMfa | None:
    """Zwei-Faktor des Benutzers mit Zeilensperre: gleichzeitige Versuche zählen so einzeln,
    und derselbe Code gilt auch bei zwei Anfragen auf einmal nur einmal."""
    return await session.get(UserMfa, user_id, with_for_update=True, populate_existing=True)


def lock_minutes(mfa: UserMfa) -> int:
    """Verbleibende Sperre in Minuten (aufgerundet), 0 ohne Sperre."""
    if mfa.locked_until is None:
        return 0
    return max(0, math.ceil((mfa.locked_until - now()).total_seconds() / 60))


def count_failure(mfa: UserMfa, settings: Settings) -> bool:
    """Falschen Code zählen (ohne Commit); True, wenn das Konto dadurch gesperrt ist.

    Gezählt wird je Konto und nicht je Sitzung: Wer das Passwort kennt, könnte sonst mit
    immer neuen Anmeldungen Codes durchprobieren. Sperre: 1, 2, 4, 8 … höchstens 60 Minuten.
    """
    mfa.failures += 1
    over = mfa.failures - settings.mfa_max_failures
    if over < 0:
        return False
    mfa.locked_until = now() + timedelta(minutes=min(60, 2 ** min(over, 6)))
    return True


def clear_failures(mfa: UserMfa) -> None:
    mfa.failures = 0
    mfa.locked_until = None


async def remove_mfa(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user_id))
    await session.execute(delete(UserMfa).where(UserMfa.user_id == user_id))


# Wer eines dieser Rechte hat, braucht Zwei-Faktor (Verwaltung von Zugängen und Daten)
MFA_PERMISSIONS = (
    "users.manage",
    "roles.manage",
    "mail.manage",
    "audit.view",
    "fields.manage",
    "settings.manage",
    "system.modules.manage",
    "privacy.manage",
    "privacy.locked",
)


# Rechte aus Modulen mit Zwei-Faktor-Pflicht (`ctx.add_permission(..., mfa=True)`), beim
# Start der App neu gefüllt
MODULE_MFA_PERMISSIONS: set[str] = set()

_waived = False  # Beispieldaten (`Settings.demo`): keine Pflicht, einrichten geht trotzdem


def waive_mfa(waived: bool) -> None:
    """Beim Erzeugen der App gesetzt, nur mit Beispieldaten."""
    global _waived
    _waived = waived


def mfa_required(permissions: frozenset[str]) -> bool:
    """Pflicht für Administratoren und jedes Verwaltungsrecht (Kern und Module)."""
    if _waived:
        return False
    return ALL in permissions or any(
        has_permission(permissions, p) for p in (*MFA_PERMISSIONS, *MODULE_MFA_PERMISSIONS)
    )
