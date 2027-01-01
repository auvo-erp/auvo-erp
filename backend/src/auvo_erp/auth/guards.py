"""Grenzen der Benutzerverwaltung.

Ein Konto (E-Mail, Passwort, Zwei-Faktor) ist global und kann mehreren Mandanten gehören.
Die Verwaltung eines Mandanten darf es deshalb nur ändern, wenn

1. sie in jedem anderen Mandanten des Kontos ebenfalls Administrator ist
   (sonst könnte sie fremde Konten übernehmen), und
2. der Zielbenutzer im eigenen Mandanten keine Rechte hat, die sie selbst nicht hat
   (sonst könnte „Benutzer verwalten“ sich zum Administrator machen).

Für sich selbst gelten diese Grenzen nicht.
"""

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access.registry import ALL, may_grant
from ..access.service import permissions_for
from ..tenants.service import set_tenant_now
from .deps import AuthContext
from .models import Membership, User
from .service import now


async def other_tenants(session: AsyncSession, auth: AuthContext, user: User) -> list:
    """Weitere Mandanten des Kontos (angenommen oder noch offen eingeladen)."""
    rows = await session.scalars(
        select(Membership.tenant_id).where(
            Membership.user_id == user.id,
            Membership.tenant_id != auth.tenant_id,
            or_(Membership.accepted_at.is_not(None), Membership.invite_expires_at > now()),
        )
    )
    return list(rows.all())


async def may_manage_account(session: AsyncSession, auth: AuthContext, user: User) -> bool:
    """Darf die Verwaltung globale Eigenschaften des Kontos ändern (Grenze 1)?"""
    if user.id == auth.user_id:
        return True
    others = await other_tenants(session, auth, user)
    try:
        for tenant_id in others:
            own = await session.get(Membership, (tenant_id, auth.user_id))
            if own is None or not own.is_active or own.accepted_at is None:
                return False
            if ALL not in await permissions_for(session, auth.user_id, tenant_id):
                return False
    finally:
        if others:
            await set_tenant_now(session, auth.tenant_id)
    return True


async def ensure_may_manage_account(session: AsyncSession, auth: AuthContext, user: User) -> None:
    if not await may_manage_account(session, auth, user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Das Konto gehört auch zu anderen Mandanten. Passwort, E-Mail und Zwei-Faktor kann "
            "nur der Benutzer selbst ändern (z. B. über „Passwort vergessen“).",
        )


async def foreign_permissions(session: AsyncSession, auth: AuthContext, user: User) -> list[str]:
    """Rechte des Zielbenutzers im Mandanten, die man selbst nicht hat (Grenze 2)."""
    if user.id == auth.user_id:
        return []
    target = await permissions_for(session, user.id, auth.tenant_id)
    return sorted(g for g in target if not may_grant(auth.permissions, g))


async def ensure_not_more_powerful(session: AsyncSession, auth: AuthContext, user: User) -> None:
    if foreign := await foreign_permissions(session, auth, user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"{user.display_name} hat Rechte, die du nicht hast ({', '.join(foreign)}). "
            "Das kann nur jemand mit mindestens diesen Rechten.",
        )


async def ensure_may_change(session: AsyncSession, auth: AuthContext, user: User) -> None:
    """Beide Grenzen: für Passwort-Link, E-Mail, Zwei-Faktor zurücksetzen."""
    await ensure_not_more_powerful(session, auth, user)
    await ensure_may_manage_account(session, auth, user)
