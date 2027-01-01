"""Wirksame Rechte, Systemrollen und Schutz des letzten Administrators."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..tenants.service import set_tenant_now
from .models import ADMIN_ROLE, GroupMember, Role, RoleAssignment, RolePermission
from .registry import ALL, ALL_READ

# Systemrollen jedes neuen Mandanten: Schlüssel → (Name, Beschreibung, Rechte)
SYSTEM_ROLES: dict[str, tuple[str, str, list[str]]] = {
    ADMIN_ROLE: (
        "Administrator",
        "Alle Rechte, auch künftiger Module. Zwei-Faktor-Anmeldung ist Pflicht.",
        [ALL],
    ),
    "office": (
        "Büro/Vertrieb",
        "Kunden und Lieferanten. Rechte für Angebote, Aufträge und Rechnungen hier ergänzen, "
        "sobald die Module aktiv sind.",
        ["parties.*"],
    ),
    "production": (
        "Produktion",
        "Kunden ansehen; später Aufträge lesen und Zeiten erfassen.",
        ["parties.read"],
    ),
    "accounting": (
        "Buchhaltung/Steuerberater",
        "Alles lesen; Exporte folgen mit den Buchhaltungsmodulen.",
        [ALL_READ],
    ),
    "readonly": ("Nur lesen", "Alle Leserechte, auch künftiger Module.", [ALL_READ]),
}


async def create_system_roles(session: AsyncSession) -> None:
    """Systemrollen im aktuellen Mandanten anlegen (ohne Commit)."""
    for key, (name, description, permissions) in SYSTEM_ROLES.items():
        role = Role(key=key, name=name, description=description, is_system=True)
        session.add(role)
        await session.flush()
        for p in permissions:
            session.add(RolePermission(role_id=role.id, permission=p))
    await session.flush()


def assigned_role_ids(user_id: uuid.UUID):
    """Rollen des Benutzers, direkt oder über seine Gruppen (im aktuellen Mandanten)."""
    groups = select(GroupMember.group_id).where(GroupMember.user_id == user_id)
    return select(RoleAssignment.role_id).where(
        or_(RoleAssignment.user_id == user_id, RoleAssignment.group_id.in_(groups))
    )


async def permissions_for(
    session: AsyncSession, user_id: uuid.UUID, tenant_id: uuid.UUID
) -> frozenset[str]:
    """Vereinigung aller Rechte aus den Rollen des Benutzers und seiner Gruppen."""
    await set_tenant_now(session, tenant_id)
    rows = await session.scalars(
        select(RolePermission.permission)
        .where(RolePermission.role_id.in_(assigned_role_ids(user_id)))
        .distinct()
    )
    return frozenset(rows.all())


async def grant_admin(session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Benutzer die Administrator-Rolle im Mandanten geben (ohne Commit)."""
    await set_tenant_now(session, tenant_id)
    role_id = await session.scalar(select(Role.id).where(Role.key == ADMIN_ROLE))
    if role_id is None:
        raise RuntimeError("Rolle 'admin' fehlt in diesem Mandanten")
    exists = await session.scalar(
        select(RoleAssignment.id).where(
            RoleAssignment.role_id == role_id, RoleAssignment.user_id == user_id
        )
    )
    if exists is None:
        session.add(RoleAssignment(role_id=role_id, user_id=user_id))
        await session.flush()


async def is_admin(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """Hat der Benutzer im aktuellen Mandanten die Administrator-Rolle?"""
    admin = select(Role.id).where(Role.key == ADMIN_ROLE)
    found = await session.scalar(
        select(func.count())
        .select_from(RoleAssignment)
        .where(
            RoleAssignment.role_id.in_(admin),
            RoleAssignment.role_id.in_(assigned_role_ids(user_id)),
        )
    )
    return bool(found)


async def ensure_admin_remains(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Nach einer Änderung prüfen: Es muss mindestens einen aktiven Administrator geben.

    Vor dem Commit aufrufen; wirft 422 und lässt die Änderung damit scheitern.
    """
    from ..auth.models import Membership, User

    await set_tenant_now(session, tenant_id)
    admin = select(Role.id).where(Role.key == ADMIN_ROLE).scalar_subquery()
    via_group = (
        select(GroupMember.user_id)
        .join(RoleAssignment, RoleAssignment.group_id == GroupMember.group_id)
        .where(RoleAssignment.role_id == admin)
    )
    direct = select(RoleAssignment.user_id).where(
        RoleAssignment.role_id == admin, RoleAssignment.user_id.is_not(None)
    )
    await session.flush()
    count = await session.scalar(
        select(func.count(func.distinct(User.id)))
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.tenant_id == tenant_id,
            Membership.is_active.is_(True),
            Membership.accepted_at.is_not(None),
            User.is_active.is_(True),
            or_(User.id.in_(direct), User.id.in_(via_group)),
        )
    )
    if not count:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Mindestens ein aktiver Administrator muss bleiben",
        )
