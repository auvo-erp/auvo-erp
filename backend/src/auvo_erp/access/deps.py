"""Rechte an Routen prüfen: `dependencies=[require("parties.write")]`."""

from fastapi import Depends, HTTPException, status

from ..auth.deps import Auth, AuthContext
from .registry import has_permission

# Geschützte Routen, die jedem angemeldeten Benutzer offenstehen (kein eigenes Recht).
# Ein Test prüft, dass alle anderen ein Recht verlangen.
AUTH_ONLY_ROUTES = {
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/switch-tenant"),
    ("POST", "/api/auth/password"),
    ("POST", "/api/auth/mfa/verify"),
    ("POST", "/api/auth/mfa/setup"),
    ("POST", "/api/auth/mfa/confirm"),
    ("POST", "/api/auth/mfa/recovery-codes"),
    ("POST", "/api/auth/mfa/disable"),
    ("GET", "/api/auth/sessions"),
    ("GET", "/api/auth/invitations"),
    ("POST", "/api/auth/invitations/{tenant_id}/accept"),
    ("POST", "/api/auth/invitations/{tenant_id}/decline"),
    ("DELETE", "/api/auth/sessions/{session_id}"),
    ("GET", "/api/menu"),
    ("GET", "/api/menu/counts"),
    # eigene persönliche Einstellungen (Favoriten der Navigation)
    ("GET", "/api/me/preferences/{key}"),
    ("PUT", "/api/me/preferences/{key}"),
    # eigenes Dashboard (Vorlagen brauchen settings.manage)
    ("GET", "/api/dashboard"),
    ("PUT", "/api/dashboard"),
    ("DELETE", "/api/dashboard"),
    # globale Suche: jede Gruppe prüft ihr Leserecht selbst
    ("POST", "/api/search"),
    # Belegfluss und offene Enden: Leserecht je Belegart bzw. Regel, geprüft in api/flow.py
    ("GET", "/api/flow/open-ends"),
    ("GET", "/api/flow/open-ends/hidden"),
    ("POST", "/api/flow/open-ends/hidden"),
    ("DELETE", "/api/flow/open-ends/hidden/{rule}/{doc_id}"),
    ("GET", "/api/flow/{kind}/{id}"),
    # Felddefinitionen braucht jedes Formular, auch ohne Verwaltungsrecht
    ("GET", "/api/fields"),
    ("GET", "/api/fields/entities"),
    ("GET", "/api/fields/{field_id}"),
}


def check(auth: AuthContext, permission: str) -> None:
    if not has_permission(auth.permissions, permission):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Dafür fehlt dir die Berechtigung")


def require(permission: str):
    """Abhängigkeit: Route nur mit diesem Recht."""

    async def _require(auth: Auth) -> AuthContext:
        check(auth, permission)
        return auth

    _require.__name__ = f"require_{permission.replace('.', '_').replace('*', 'all')}"
    return Depends(_require)


def require_any(*permissions: str):
    """Abhängigkeit: Route mit mindestens einem dieser Rechte."""

    async def _require_any(auth: Auth) -> AuthContext:
        if not any(has_permission(auth.permissions, p) for p in permissions):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Dafür fehlt dir die Berechtigung")
        return auth

    return Depends(_require_any)
