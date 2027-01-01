"""Anmeldung prüfen: aktueller Benutzer, CSRF-Schutz, öffentliche Routen."""

import uuid
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from ..access.service import permissions_for
from ..tenants.service import set_tenant_now
from .mfa import MfaState, mfa_enabled, mfa_required
from .service import COOKIE_NAME, resolve_session

# Einzige Routen ohne Anmeldung. Ein Test prüft, dass alle anderen geschützt sind.
PUBLIC_ROUTES = {
    ("GET", "/api/health"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"),
    ("POST", "/api/auth/password-forgot"),
    ("POST", "/api/auth/activation/info"),
    ("POST", "/api/auth/activation"),
}

CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "AuvoERP"
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class AuthContext:
    """Wer fragt an, in welchem Mandanten, mit welchen Rechten."""

    user_id: uuid.UUID
    email: str
    display_name: str
    tenant_id: uuid.UUID
    session_id: uuid.UUID
    # ok | pending (Code fehlt noch) | setup (Pflicht, aber nicht eingerichtet)
    mfa_state: MfaState
    permissions: frozenset[str] = field(default_factory=frozenset)


MFA_MISSING = "Zwei-Faktor-Anmeldung erforderlich"


async def current_auth_any(request: Request) -> AuthContext:
    """Angemeldet, auch wenn der zweite Faktor noch fehlt.

    Nur für /api/auth/me und die Zwei-Faktor-Routen. Alles andere nutzt `current_auth`.
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Nicht angemeldet")
    settings = request.app.state.settings
    async with request.app.state.sessionmaker() as session:
        resolved = await resolve_session(session, settings, token)
        if resolved is None:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "Sitzung abgelaufen, bitte neu anmelden"
            )
        s, user = resolved.auth_session, resolved.user
        await set_tenant_now(session, s.tenant_id)
        permissions = await permissions_for(session, user.id, s.tenant_id)
        if not s.mfa_passed:
            state: MfaState = "pending"
        elif mfa_required(permissions) and not await mfa_enabled(session, user.id):
            state = "setup"
        else:
            state = "ok"
    ctx = AuthContext(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        tenant_id=s.tenant_id,
        session_id=s.id,
        mfa_state=state,
        permissions=permissions,
    )
    request.state.tenant_id = s.tenant_id
    request.state.auth = ctx
    return ctx


async def current_auth(
    auth: Annotated[AuthContext, Depends(current_auth_any)],
) -> AuthContext:
    """Abhängigkeit für jede geschützte Route: angemeldet und zweiter Faktor erledigt."""
    if auth.mfa_state != "ok":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, MFA_MISSING)
    return auth


Auth = Annotated[AuthContext, Depends(current_auth)]
AuthAny = Annotated[AuthContext, Depends(current_auth_any)]


async def csrf_guard(request: Request, call_next):
    """Ändernde Anfragen brauchen einen eigenen Header.

    Fremde Webseiten können ihn nicht ohne CORS-Freigabe setzen; zusammen mit dem
    SameSite-Cookie verhindert das Cross-Site-Request-Forgery.
    """
    if (
        request.method in _UNSAFE
        and request.url.path.startswith("/api/")
        and request.headers.get(CSRF_HEADER) != CSRF_VALUE
    ):
        return JSONResponse(
            {"detail": "Anfrage abgelehnt: Kennzeichnung fehlt (CSRF-Schutz)"},
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return await call_next(request)
