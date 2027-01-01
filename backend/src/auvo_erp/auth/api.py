"""Anmeldung und eigenes Konto: /api/auth"""

import uuid
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access.service import permissions_for
from ..audit.service import Actor, record
from ..deps import GlobalSession, actor_of
from ..mail.notify import notify_security, send_link_mail
from ..modules.tenant import active_modules_of
from ..tenants.models import Tenant
from .deps import Auth, AuthAny
from .mfa import mfa_enabled, mfa_required, remaining_recovery_codes
from .models import AuthSession, Membership, User, UserToken
from .passwords import password_problem
from .schemas import (
    ActivationIn,
    ActivationInfo,
    ActivationTokenIn,
    InvitationOut,
    LoginIn,
    LoginOut,
    MeOut,
    MeUser,
    MfaInfo,
    PasswordChangeIn,
    PasswordForgotIn,
    SwitchTenantIn,
    TenantOut,
)
from .service import (
    COOKIE_NAME,
    DEVICE_COOKIE,
    LoginError,
    activation_path,
    authenticate,
    check_own_password,
    device_cookie,
    expire_user_tokens,
    find_user_token,
    forgot_throttled,
    hash_token,
    issue_user_token,
    known_device,
    normalize_email,
    now,
    revoke_sessions,
    set_password,
    start_session,
    user_tenants,
)

router = APIRouter(prefix="/auth", tags=["Anmeldung"])


def _client(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    return ip, request.headers.get("user-agent")


def set_session_cookie(request: Request, response: Response, token: str, remember: bool) -> None:
    settings = request.app.state.settings
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
        # ohne „Angemeldet bleiben“ endet das Cookie mit dem Browser
        max_age=settings.session_max_days * 86400 if remember else None,
    )


def remember_device(request: Request, response: Response, user_id: uuid.UUID) -> None:
    """Gerät nach vollständiger Anmeldung als bekannt kennzeichnen (siehe `authenticate`)."""
    settings = request.app.state.settings
    if known_device(settings, request.cookies.get(DEVICE_COOKIE), user_id):
        return
    if value := device_cookie(settings, user_id):
        response.set_cookie(
            DEVICE_COOKIE,
            value,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="strict",
            path="/api/auth",
            max_age=365 * 86400,
        )


def _field_error(field: str, msg: str) -> HTTPException:
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        [{"type": "value_error", "loc": ["body", field], "msg": msg}],
    )


async def build_me(
    session: AsyncSession,
    user: User,
    tenant_id: uuid.UUID,
    permissions: frozenset[str],
    *,
    mfa_passed: bool = True,
) -> MeOut:
    tenants = await user_tenants(session, user.id)
    current = next(t for t in tenants if t.id == tenant_id)
    enabled = await mfa_enabled(session, user.id)
    required = mfa_required(permissions)
    state = "pending" if not mfa_passed else "setup" if required and not enabled else "ok"
    return MeOut(
        user=MeUser(id=user.id, email=user.email, display_name=user.display_name),
        tenant=TenantOut.model_validate(current),
        tenants=[TenantOut.model_validate(t) for t in tenants],
        # Solange der zweite Faktor fehlt, keine Rechte preisgeben
        permissions=sorted(permissions) if state == "ok" else [],
        modules=sorted(await active_modules_of(session, tenant_id)) if state == "ok" else [],
        mfa=MfaInfo(
            state=state,
            enabled=enabled,
            required=required,
            recovery_codes_left=await remaining_recovery_codes(session, user.id) if enabled else 0,
        ),
    )


async def login_user(
    request: Request,
    response: Response,
    session: AsyncSession,
    user: User,
    *,
    remember: bool,
    tenant_slug: str | None = None,
    summary: str = "Angemeldet",
) -> LoginOut:
    """Sitzung für einen geprüften Benutzer starten und Cookie setzen (mit Commit)."""
    tenants = await user_tenants(session, user.id)
    if not tenants:
        await session.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Kein Zugang zu einem Mandanten")
    if tenant_slug:
        tenant = next((t for t in tenants if t.slug == tenant_slug), None)
        if tenant is None:
            await session.commit()
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Kein Zugang zu diesem Mandanten")
    else:
        tenant = next((t for t in tenants if t.id == user.last_tenant_id), tenants[0])

    ip, agent = _client(request)
    settings = request.app.state.settings
    # Mit eingerichtetem Zwei-Faktor gilt die Sitzung erst nach dem Code
    has_mfa = await mfa_enabled(session, user.id)
    token = await start_session(
        session,
        settings,
        user,
        tenant.id,
        remember=remember,
        ip=ip,
        user_agent=agent,
        mfa_passed=not has_mfa,
    )
    record(
        session,
        tenant_id=tenant.id,
        category="login",
        action="login",
        summary=summary + (" (Code ausstehend)" if has_mfa else ""),
        actor=Actor(user.id, user.email, ip),
        entity_type="user",
        entity_id=user.id,
    )
    await session.commit()
    set_session_cookie(request, response, token, remember)
    if has_mfa:
        return LoginOut(status="mfa_required")
    remember_device(request, response, user.id)
    perms = await permissions_for(session, user.id, tenant.id)
    me = await build_me(session, user, tenant.id, perms)
    return LoginOut(status="mfa_setup_required" if me.mfa.state == "setup" else "ok", me=me)


async def _record_failed_login(
    session: AsyncSession, email: str, ip: str | None, exc: LoginError
) -> None:
    """Fehlversuch protokollieren: im Mandanten des Kontos, bei unbekannter E-Mail ohne."""
    await session.rollback()
    email = normalize_email(email)
    user = await session.scalar(select(User).where(User.email == email))
    tenant_id = None
    if user is not None:
        tenant_id = user.last_tenant_id
        if tenant_id is None:
            tenants = await user_tenants(session, user.id)
            tenant_id = tenants[0].id if tenants else None
    locked = user is not None and user.locked_until is not None and user.locked_until > now()
    record(
        session,
        tenant_id=tenant_id,
        category="login",
        action="login.locked" if exc.status == 429 or locked else "login.failed",
        summary=(
            "Anmeldung abgelehnt: zu viele Fehlversuche"
            if exc.status == 429 or locked
            else "Anmeldung fehlgeschlagen"
        ),
        actor=Actor(user.id if user else None, email[:254], ip),
        entity_type="user" if user else None,
        entity_id=user.id if user else None,
    )
    await session.commit()


@router.post("/login", response_model=LoginOut)
async def login(
    data: LoginIn, request: Request, response: Response, session: GlobalSession
) -> LoginOut:
    ip, _ = _client(request)
    try:
        user = await authenticate(
            session,
            request.app.state.settings,
            data.email,
            data.password,
            ip,
            request.cookies.get(DEVICE_COOKIE),
        )
    except LoginError as exc:
        await _record_failed_login(session, data.email, ip, exc)
        raise HTTPException(exc.status, exc.message) from exc
    return await login_user(
        request, response, session, user, remember=data.remember, tenant_slug=data.tenant
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, session: GlobalSession) -> Response:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        s = await session.scalar(
            select(AuthSession).where(AuthSession.token_hash == hash_token(token))
        )
        if s is not None and s.revoked_at is None:
            s.revoked_at = now()
            user = await session.get(User, s.user_id)
            record(
                session,
                tenant_id=s.tenant_id,
                category="login",
                action="logout",
                summary="Abgemeldet",
                actor=Actor(s.user_id, user.email if user else None, _client(request)[0]),
                entity_type="user",
                entity_id=s.user_id,
            )
            await session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@router.get("/me", response_model=MeOut)
async def me(auth: AuthAny, session: GlobalSession) -> MeOut:
    """Eigenes Profil; auch vor dem zweiten Faktor, dann mit mfa.state = pending/setup."""
    user = await session.get(User, auth.user_id)
    assert user is not None
    return await build_me(
        session, user, auth.tenant_id, auth.permissions, mfa_passed=auth.mfa_state != "pending"
    )


@router.post("/switch-tenant", response_model=MeOut)
async def switch_tenant(
    data: SwitchTenantIn, auth: Auth, request: Request, session: GlobalSession
) -> MeOut:
    tenants = await user_tenants(session, auth.user_id)
    if not any(t.id == data.tenant_id for t in tenants):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Kein Zugang zu diesem Mandanten")
    s = await session.get(AuthSession, auth.session_id)
    user = await session.get(User, auth.user_id)
    assert s is not None and user is not None
    s.tenant_id = data.tenant_id
    user.last_tenant_id = data.tenant_id
    record(
        session,
        tenant_id=data.tenant_id,
        category="login",
        action="login.switch_tenant",
        summary="In diesen Mandanten gewechselt",
        actor=actor_of(request, auth),
        entity_type="user",
        entity_id=user.id,
    )
    await session.commit()
    perms = await permissions_for(session, user.id, data.tenant_id)
    return await build_me(session, user, data.tenant_id, perms)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    data: PasswordChangeIn, auth: Auth, request: Request, session: GlobalSession
) -> None:
    user = await session.get(User, auth.user_id)
    assert user is not None
    if problem := check_own_password(user, data.current_password):
        raise _field_error("current_password", problem)
    if problem := password_problem(data.new_password, user.email):
        raise _field_error("new_password", problem)
    set_password(user, data.new_password)
    await expire_user_tokens(session, user.id)
    # Andere Geräte abmelden, diese Sitzung bleibt
    await revoke_sessions(session, user.id, except_id=auth.session_id)
    await notify_security(
        session,
        request.app.state.settings,
        tenant_id=auth.tenant_id,
        user_id=user.id,
        email=user.email,
        user_name=user.display_name,
        change="Passwort geändert",
        details="Alle anderen Geräte wurden abgemeldet.",
        at=now(),
        created_by=user.id,
    )
    record(
        session,
        tenant_id=auth.tenant_id,
        category="access",
        action="password.changed",
        summary="Eigenes Passwort geändert, andere Geräte abgemeldet",
        actor=actor_of(request, auth),
        entity_type="user",
        entity_id=user.id,
    )
    await session.commit()


FORGOT_ANSWER = (
    "Wenn die Adresse zu einem Konto gehört, ist eine Mail mit einem Link unterwegs. "
    "Bitte auch im Spam-Ordner nachsehen."
)
FORGOT_INTERVAL = timedelta(minutes=5)


@router.post("/password-forgot", status_code=status.HTTP_202_ACCEPTED)
async def password_forgot(
    data: PasswordForgotIn, request: Request, session: GlobalSession
) -> dict[str, str]:
    """Link für ein neues Passwort per Mail. Antwortet immer gleich, damit sich nicht
    erkennen lässt, ob es ein Konto gibt. Je Konto höchstens eine Mail in 5 Minuten."""
    ip, _ = _client(request)
    if forgot_throttled(ip):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Zu viele Anfragen. Bitte später erneut versuchen."
        )
    settings = request.app.state.settings
    user = await session.scalar(select(User).where(User.email == normalize_email(data.email)))
    if user is None or not user.is_active:
        return {"detail": FORGOT_ANSWER}
    tenants = await user_tenants(session, user.id)
    if not tenants:
        return {"detail": FORGOT_ANSWER}
    tenant = next((t for t in tenants if t.id == user.last_tenant_id), tenants[0])
    # Werte festhalten: ein Rollback unten lässt die geladenen Objekte verfallen
    user_id, email, tenant_id = user.id, user.email, tenant.id
    recent = await session.scalar(
        select(UserToken.id).where(
            UserToken.user_id == user.id,
            UserToken.created_by.is_(None),
            UserToken.created_at > now() - FORGOT_INTERVAL,
        )
    )
    if recent is not None:
        return {"detail": FORGOT_ANSWER}
    purpose = "activation" if user.password_hash is None else "password_reset"
    token, expires = await issue_user_token(session, settings, user.id, purpose, None)
    mail = await send_link_mail(
        session,
        settings,
        tenant_id=tenant.id,
        user_id=user.id,
        email=user.email,
        user_name=user.display_name,
        purpose=purpose,
        path=activation_path(token),
        expires=expires,
    )
    if mail is None:
        await session.rollback()  # ohne Mailkonto kein offener Link
    record(
        session,
        tenant_id=tenant_id,
        category="login",
        action="password.forgot",
        summary="Neues Passwort angefordert"
        + ("" if mail else " – nicht gesendet, kein Mailkonto eingerichtet"),
        actor=Actor(user_id, email, ip),
        entity_type="user",
        entity_id=user_id,
    )
    await session.commit()
    return {"detail": FORGOT_ANSWER}


# Das Token steht im Fragment des Links (/aktivieren#…) und im Anfragekörper, nie im Pfad:
# so landet es nicht in Zugriffslogs von Server und Proxy und nicht im Referrer.
@router.post("/activation/info", response_model=ActivationInfo)
async def activation_info(data: ActivationTokenIn, session: GlobalSession) -> ActivationInfo:
    found = await find_user_token(session, data.token)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link ungültig oder abgelaufen")
    ut, user = found
    return ActivationInfo(email=user.email, display_name=user.display_name, purpose=ut.purpose)


@router.post("/activation", response_model=LoginOut)
async def activate(
    data: ActivationIn, request: Request, response: Response, session: GlobalSession
) -> LoginOut:
    """Einladung annehmen oder neues Passwort setzen; meldet danach an."""
    found = await find_user_token(session, data.token)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link ungültig oder abgelaufen")
    ut, user = found
    if problem := password_problem(data.password, user.email):
        raise _field_error("password", problem)
    set_password(user, data.password)
    ut.used_at = now()
    await expire_user_tokens(session, user.id)
    await revoke_sessions(session, user.id)
    if ut.purpose == "password_reset" and (tenants := await user_tenants(session, user.id)):
        tenant = next((t for t in tenants if t.id == user.last_tenant_id), tenants[0])
        await notify_security(
            session,
            request.app.state.settings,
            tenant_id=tenant.id,
            user_id=user.id,
            email=user.email,
            user_name=user.display_name,
            change="Neues Passwort über einen Link festgelegt",
            details="Alle Geräte wurden abgemeldet.",
            at=now(),
            created_by=user.id,
        )
    summary = (
        "Einladung angenommen, Passwort festgelegt"
        if ut.purpose == "activation"
        else "Neues Passwort über Einmal-Link festgelegt"
    )
    return await login_user(request, response, session, user, remember=False, summary=summary)


# ---------- Einladungen in weitere Mandanten (eigenes Konto) ----------


def _open_invitations():
    return (
        select(Membership, Tenant, User.display_name)
        .join(Tenant, Tenant.id == Membership.tenant_id)
        .outerjoin(User, User.id == Membership.invited_by)
        .where(
            Membership.accepted_at.is_(None),
            Membership.invite_expires_at > now(),
            Tenant.archived_at.is_(None),
        )
    )


@router.get("/invitations", response_model=list[InvitationOut])
async def my_invitations(auth: Auth, session: GlobalSession) -> list[InvitationOut]:
    """Offene Einladungen des eigenen Kontos."""
    rows = await session.execute(
        _open_invitations().where(Membership.user_id == auth.user_id).order_by(Tenant.name)
    )
    return [
        InvitationOut(
            tenant_id=t.id, tenant_name=t.name, invited_by=inviter, expires_at=m.invite_expires_at
        )
        for m, t, inviter in rows.all()
    ]


async def _my_invitation(session: AsyncSession, auth, tenant_id: uuid.UUID) -> tuple:
    row = (
        await session.execute(
            _open_invitations().where(
                Membership.user_id == auth.user_id, Membership.tenant_id == tenant_id
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Einladung nicht gefunden oder abgelaufen")
    return row


@router.post("/invitations/{tenant_id}/accept", status_code=status.HTTP_204_NO_CONTENT)
async def accept_invitation(
    tenant_id: uuid.UUID, auth: Auth, request: Request, session: GlobalSession
) -> Response:
    membership, tenant, _ = await _my_invitation(session, auth, tenant_id)
    membership.accepted_at = now()
    membership.invite_expires_at = None
    record(
        session,
        tenant_id=tenant.id,
        category="access",
        action="user.invitation_accepted",
        summary=f"{auth.display_name} ({auth.email}) hat die Einladung angenommen",
        actor=actor_of(request, auth),
        entity_type="user",
        entity_id=auth.user_id,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/invitations/{tenant_id}/decline", status_code=status.HTTP_204_NO_CONTENT)
async def decline_invitation(
    tenant_id: uuid.UUID, auth: Auth, request: Request, session: GlobalSession
) -> Response:
    from .users_api import remove_membership

    _, tenant, _ = await _my_invitation(session, auth, tenant_id)
    await remove_membership(session, tenant.id, auth.user_id)
    record(
        session,
        tenant_id=tenant.id,
        category="access",
        action="user.invitation_declined",
        summary=f"{auth.display_name} ({auth.email}) hat die Einladung abgelehnt",
        actor=actor_of(request, auth),
        entity_type="user",
        entity_id=auth.user_id,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
