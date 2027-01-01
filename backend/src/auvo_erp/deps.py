"""Gemeinsame FastAPI-Abhängigkeiten."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from .audit.service import Actor, set_actor
from .auth.deps import Auth, AuthContext
from .tenants.service import set_tenant_now


def actor_of(request: Request, auth: AuthContext | None = None) -> Actor:
    """Wer handelt, für das Audit-Log."""
    auth = auth or getattr(request.state, "auth", None)
    ip = request.client.host if request.client else None
    if auth is None:
        return Actor(None, None, ip)
    return Actor(auth.user_id, auth.email, ip)


async def get_session(request: Request, auth: Auth) -> AsyncIterator[AsyncSession]:
    """Datenbanksitzung für angemeldete Benutzer, gebunden an deren Mandanten (RLS)."""
    async with request.app.state.sessionmaker() as session:
        await set_tenant_now(session, auth.tenant_id)
        set_actor(session, actor_of(request, auth), auth.tenant_id)
        # für Angaben, die nur mit eigenem Recht sichtbar sind (gesperrte Kunden)
        session.info["permissions"] = auth.permissions
        yield session


async def get_global_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Sitzung ohne Mandant: nur für globale Tabellen (Benutzer, Sitzungen, Mandanten).

    Mandantenbezogene Tabellen erscheinen darin leer. Prüfungen auf Anmeldung und
    Mandant muss die Route selbst vornehmen.
    """
    async with request.app.state.sessionmaker() as session:
        auth = getattr(request.state, "auth", None)
        set_actor(session, actor_of(request), auth.tenant_id if auth else None)
        yield session


Session = Annotated[AsyncSession, Depends(get_session)]
GlobalSession = Annotated[AsyncSession, Depends(get_global_session)]
