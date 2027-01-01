"""Zwei-Faktor und eigene Sitzungen: /api/auth/mfa, /api/auth/sessions"""

import uuid

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select

from ..access.service import permissions_for
from ..audit.service import record
from ..deps import GlobalSession, actor_of
from ..mail.notify import notify_security
from .api import _field_error, build_me, remember_device
from .deps import Auth, AuthAny, AuthContext
from .mfa import (
    check_totp,
    clear_failures,
    count_failure,
    decrypt_secret,
    encrypt_secret,
    get_mfa,
    issue_recovery_codes,
    lock_minutes,
    locked_mfa,
    mfa_required,
    new_secret,
    provisioning_uri,
    qr_svg,
    remove_mfa,
    verify_second_factor,
)
from .models import AuthSession, User, UserMfa
from .schemas import (
    MeOut,
    MfaCodeIn,
    MfaDisableIn,
    MfaSetupOut,
    RecoveryCodesOut,
    SessionOut,
)
from .service import check_own_password, ip_blocked, ip_failed, now, revoke_sessions

router = APIRouter(prefix="/auth", tags=["Zwei-Faktor und Sitzungen"])

WRONG_CODE = "Code ist falsch oder schon benutzt"


async def _notify(
    session, request: Request, auth: AuthContext, change: str, details: str = ""
) -> None:
    await notify_security(
        session,
        request.app.state.settings,
        tenant_id=auth.tenant_id,
        user_id=auth.user_id,
        email=auth.email,
        user_name=auth.display_name,
        change=change,
        details=details,
        at=now(),
        created_by=auth.user_id,
    )


def _event(
    session, request: Request, auth: AuthContext, action: str, summary: str, category="login"
) -> None:
    record(
        session,
        tenant_id=auth.tenant_id,
        category=category,
        action=action,
        summary=summary,
        actor=actor_of(request, auth),
        entity_type="user",
        entity_id=auth.user_id,
    )


def _not_pending(auth: AuthContext) -> None:
    if auth.mfa_state == "pending":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bitte zuerst den Code eingeben")


def _minutes(mfa: UserMfa) -> str:
    n = max(1, lock_minutes(mfa))
    return "1 Minute" if n == 1 else f"{n} Minuten"


def _not_locked(mfa: UserMfa | None) -> None:
    if mfa is not None and lock_minutes(mfa):
        raise _field_error(
            "code", f"Zu viele falsche Codes. Bitte in {_minutes(mfa)} erneut versuchen."
        )


async def _count_failure(session, request: Request, auth: AuthContext, mfa: UserMfa) -> bool:
    """Falschen Code zählen; bei Sperre protokollieren und beim ersten Mal warnen."""
    settings = request.app.state.settings
    if not count_failure(mfa, settings):
        return False
    _event(
        session,
        request,
        auth,
        "mfa.locked",
        f"Zu viele falsche Codes, Zwei-Faktor für {_minutes(mfa)} gesperrt",
    )
    if mfa.failures == settings.mfa_max_failures:
        await _notify(
            session,
            request,
            auth,
            "Zu viele falsche Codes bei der Zwei-Faktor-Anmeldung",
            "Wer die Codes eingegeben hat, kannte dein Passwort oder war schon angemeldet. "
            "Warst du es nicht, ändere sofort dein Passwort.",
        )
    return True


@router.post("/mfa/verify", response_model=MeOut)
async def verify(
    data: MfaCodeIn, auth: AuthAny, request: Request, response: Response, session: GlobalSession
) -> MeOut:
    """Zweiter Schritt der Anmeldung: TOTP-Code oder Wiederherstellungscode."""
    settings = request.app.state.settings
    s = await session.get(AuthSession, auth.session_id)
    user = await session.get(User, auth.user_id)
    assert s is not None and user is not None
    if not s.mfa_passed:
        ip = request.client.host if request.client else None
        if ip_blocked(ip):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Zu viele Fehlversuche. Bitte später erneut versuchen.",
            )
        mfa = await locked_mfa(session, user.id)
        _not_locked(mfa)
        if not await verify_second_factor(session, settings, user.id, data.code):
            ip_failed(ip)
            s.mfa_failures += 1
            if mfa is not None and await _count_failure(session, request, auth, mfa):
                s.revoked_at = now()
                await session.commit()
                raise HTTPException(
                    status.HTTP_401_UNAUTHORIZED,
                    f"Zu viele falsche Codes. Bitte in {_minutes(mfa)} neu anmelden.",
                )
            if s.mfa_failures >= settings.mfa_max_failures:
                s.revoked_at = now()
                _event(
                    session,
                    request,
                    auth,
                    "mfa.locked",
                    "Zu viele falsche Codes, Sitzung beendet",
                )
                await session.commit()
                raise HTTPException(
                    status.HTTP_401_UNAUTHORIZED, "Zu viele falsche Codes, bitte neu anmelden"
                )
            _event(session, request, auth, "mfa.failed", "Falscher Bestätigungscode")
            await session.commit()
            raise _field_error("code", WRONG_CODE)
        s.mfa_passed = True
        s.mfa_failures = 0
        if mfa is not None:
            clear_failures(mfa)
        _event(session, request, auth, "mfa.verified", "Zweiter Faktor bestätigt")
        await session.commit()
        remember_device(request, response, user.id)
    perms = await permissions_for(session, user.id, auth.tenant_id)
    return await build_me(session, user, auth.tenant_id, perms)


@router.post("/mfa/setup", response_model=MfaSetupOut)
async def setup(auth: AuthAny, request: Request, session: GlobalSession) -> MfaSetupOut:
    """Einrichtung beginnen: neues Geheimnis (ersetzt eine unbestätigte Einrichtung)."""
    _not_pending(auth)
    settings = request.app.state.settings
    mfa = await get_mfa(session, auth.user_id)
    if mfa is not None and mfa.confirmed_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Zwei-Faktor ist bereits eingerichtet")
    secret = new_secret()
    encrypted = encrypt_secret(settings, secret)
    if mfa is None:
        session.add(UserMfa(user_id=auth.user_id, secret_encrypted=encrypted))
    else:
        mfa.secret_encrypted = encrypted
        mfa.last_step = None
    await session.commit()
    uri = provisioning_uri(secret, auth.email)
    return MfaSetupOut(secret=secret, uri=uri, qr_svg=qr_svg(uri))


@router.post("/mfa/confirm", response_model=RecoveryCodesOut)
async def confirm(
    data: MfaCodeIn, auth: AuthAny, request: Request, session: GlobalSession
) -> RecoveryCodesOut:
    """Einrichtung mit dem ersten Code bestätigen. Liefert die Wiederherstellungscodes."""
    _not_pending(auth)
    settings = request.app.state.settings
    mfa = await get_mfa(session, auth.user_id)
    if mfa is None or mfa.confirmed_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Keine offene Einrichtung")
    if not check_totp(mfa, decrypt_secret(settings, mfa.secret_encrypted), data.code):
        raise _field_error("code", WRONG_CODE)
    mfa.confirmed_at = now()
    codes = await issue_recovery_codes(session, auth.user_id)
    # Andere Geräte haben den zweiten Faktor nicht gezeigt: abmelden
    await revoke_sessions(session, auth.user_id, except_id=auth.session_id)
    _event(session, request, auth, "mfa.enabled", "Zwei-Faktor-Anmeldung eingerichtet", "access")
    await _notify(
        session,
        request,
        auth,
        "Zwei-Faktor-Anmeldung eingerichtet",
        "Andere Geräte wurden abgemeldet.",
    )
    await session.commit()
    return RecoveryCodesOut(codes=codes)


@router.post("/mfa/recovery-codes", response_model=RecoveryCodesOut)
async def new_recovery_codes(
    data: MfaCodeIn, auth: Auth, request: Request, session: GlobalSession
) -> RecoveryCodesOut:
    """Neue Wiederherstellungscodes; verlangt einen aktuellen Code aus der App."""
    mfa = await locked_mfa(session, auth.user_id)
    if mfa is None or mfa.confirmed_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Zwei-Faktor ist nicht eingerichtet")
    _not_locked(mfa)
    secret = decrypt_secret(request.app.state.settings, mfa.secret_encrypted)
    if not check_totp(mfa, secret, data.code):
        await _count_failure(session, request, auth, mfa)
        await session.commit()
        raise _field_error("code", WRONG_CODE)
    clear_failures(mfa)
    codes = await issue_recovery_codes(session, auth.user_id)
    _event(
        session,
        request,
        auth,
        "mfa.recovery_codes",
        "Neue Wiederherstellungscodes erzeugt",
        "access",
    )
    await session.commit()
    return RecoveryCodesOut(codes=codes)


@router.post("/mfa/disable", status_code=status.HTTP_204_NO_CONTENT)
async def disable(data: MfaDisableIn, auth: Auth, request: Request, session: GlobalSession) -> None:
    if mfa_required(auth.permissions):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Für Administratoren ist die Zwei-Faktor-Anmeldung Pflicht",
        )
    user = await session.get(User, auth.user_id)
    assert user is not None
    if problem := check_own_password(user, data.password):
        raise _field_error("password", problem)
    await remove_mfa(session, auth.user_id)
    _event(session, request, auth, "mfa.disabled", "Zwei-Faktor-Anmeldung ausgeschaltet", "access")
    await _notify(session, request, auth, "Zwei-Faktor-Anmeldung ausgeschaltet")
    await session.commit()


# ---------- Eigene Sitzungen ----------


@router.get("/sessions", response_model=list[SessionOut])
async def my_sessions(auth: Auth, session: GlobalSession) -> list[SessionOut]:
    """Angemeldete Geräte des Benutzers (alle Mandanten), neueste zuerst."""
    t = now()
    rows = await session.scalars(
        select(AuthSession)
        .where(
            AuthSession.user_id == auth.user_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > t,
        )
        .order_by(AuthSession.last_seen_at.desc())
    )
    return [
        SessionOut(
            id=s.id,
            created_at=s.created_at,
            last_seen_at=s.last_seen_at,
            ip=s.ip,
            user_agent=s.user_agent,
            remember=s.remember,
            current=s.id == auth.session_id,
        )
        for s in rows
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def end_session(
    session_id: uuid.UUID, auth: Auth, request: Request, session: GlobalSession
) -> Response:
    if session_id == auth.session_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Diese Sitzung bitte über „Abmelden“ beenden"
        )
    s = await session.get(AuthSession, session_id)
    if s is None or s.user_id != auth.user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sitzung nicht gefunden")
    if s.revoked_at is None:
        s.revoked_at = now()
        _event(session, request, auth, "session.ended", "Sitzung auf anderem Gerät beendet")
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
