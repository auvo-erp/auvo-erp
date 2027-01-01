"""Rollen, Gruppen und Rechte im aktuellen Mandanten: /api/access

Schutz vor Rechteausweitung: Wer Rollen bearbeitet oder vergibt, kann nur Rechte weitergeben,
die er selbst hat. Muster wie "*.read" darf nur vergeben, wer das Muster selbst hat oder "*".
"""

import re
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit.service import record
from ..auth.deps import Auth, AuthContext
from ..auth.models import Membership, User
from ..deps import Session
from ..mail.notify import notify_security
from .deps import require, require_any
from .models import ADMIN_ROLE, Group, GroupMember, Role, RoleAssignment, RolePermission
from .registry import (
    CORE_PERMISSIONS,
    PermissionDef,
    may_grant,
    valid_grant,
)
from .schemas import (
    GroupCreate,
    GroupOut,
    GroupPatch,
    PermissionOut,
    RoleCreate,
    RoleOut,
    RolePatch,
    UserAccess,
    UserRolesIn,
)
from .service import ensure_admin_remains, permissions_for

router = APIRouter(prefix="/access", tags=["Rollen und Rechte"])

MANAGE_ROLES = require("roles.manage")
MANAGE_USERS = require("users.manage")


def _event(
    session: AsyncSession,
    auth: AuthContext,
    action: str,
    summary: str,
    entity_type: str,
    entity_id: object,
    changes: dict | None = None,
) -> None:
    record(
        session,
        tenant_id=auth.tenant_id,
        category="access",
        action=action,
        summary=summary,
        entity_type=entity_type,
        entity_id=entity_id,
        changes=changes,
    )


def _set_diff(old, new) -> dict[str, list] | None:
    """{"hinzugefügt": […], "entfernt": […]} oder None, wenn gleich."""
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    if not added and not removed:
        return None
    return {"hinzugefügt": added, "entfernt": removed}


async def _role_names(session: AsyncSession, ids) -> list[str]:
    if not ids:
        return []
    return sorted((await session.scalars(select(Role.name).where(Role.id.in_(ids)))).all())


async def _user_names(session: AsyncSession, ids) -> list[str]:
    if not ids:
        return []
    rows = await session.scalars(select(User.display_name).where(User.id.in_(ids)))
    return sorted(rows.all())


def catalog(request: Request) -> list[PermissionDef]:
    """Alle bekannten Rechte: Kern und aktive Module."""
    names = {
        m.key: m.manifest.name for m in getattr(request.app.state, "modules", []) if m.manifest
    }
    result = list(CORE_PERMISSIONS)
    for p in request.app.state.module_context.permissions:
        result.append(
            PermissionDef(
                key=p.key,
                label=p.label,
                group=p.group or names.get(p.module, p.module),
                module=p.module,
                description="; ".join(
                    x for x in (p.description, "Zwei-Faktor-Pflicht" if p.mfa else "") if x
                ),
            )
        )
    return result


def _may_grant(auth: AuthContext, grant: str) -> bool:
    return may_grant(auth.permissions, grant)


def _check_grants(auth: AuthContext, grants: list[str], known: list[str]) -> list[str]:
    grants = sorted(set(grants))
    unknown = [g for g in grants if not valid_grant(g, known)]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Unbekannte Rechte: " + ", ".join(unknown)
        )
    foreign = [g for g in grants if not _may_grant(auth, g)]
    if foreign:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Du kannst nur Rechte vergeben, die du selbst hast: " + ", ".join(foreign),
        )
    return grants


async def _role_grants(
    session: AsyncSession, role_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    result: dict[uuid.UUID, list[str]] = defaultdict(list)
    if role_ids:
        rows = await session.execute(
            select(RolePermission.role_id, RolePermission.permission).where(
                RolePermission.role_id.in_(role_ids)
            )
        )
        for rid, perm in rows:
            result[rid].append(perm)
    return result


async def _check_roles_assignable(
    session: AsyncSession, auth: AuthContext, role_ids: list[uuid.UUID]
) -> None:
    """Rollen müssen existieren, und der Vergebende muss alle ihre Rechte selbst haben."""
    roles = (await session.scalars(select(Role).where(Role.id.in_(role_ids)))).all()
    if len(roles) != len(set(role_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unbekannte Rolle")
    grants = await _role_grants(session, list(role_ids))
    for role in roles:
        if not all(_may_grant(auth, g) for g in grants[role.id]):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Die Rolle „{role.name}“ enthält Rechte, die du selbst nicht hast",
            )


async def _check_members(
    session: AsyncSession, auth: AuthContext, user_ids: list[uuid.UUID]
) -> None:
    if not user_ids:
        return
    found = await session.scalar(
        select(func.count()).where(
            Membership.tenant_id == auth.tenant_id, Membership.user_id.in_(user_ids)
        )
    )
    if found != len(set(user_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unbekannter Benutzer")


# ---------- Rechte ----------


@router.get(
    "/permissions",
    response_model=list[PermissionOut],
    dependencies=[require_any("roles.manage", "users.manage")],
)
async def list_permissions(request: Request, session: Session) -> list[PermissionOut]:
    """Rechte von Kern und den im Mandanten aktiven Modulen. Vergebene Rechte inaktiver
    Module bleiben in den Rollen erhalten (`catalog` prüft weiter gegen alle)."""
    from ..modules.tenant import active_modules

    active = await active_modules(session)
    return [
        PermissionOut(**vars(p))
        for p in catalog(request)
        if p.module == "core" or p.module in active
    ]


# ---------- Rollen ----------


async def _role_out(session: AsyncSession, roles: list[Role]) -> list[RoleOut]:
    ids = [r.id for r in roles]
    grants = await _role_grants(session, ids)
    users = dict(
        (
            await session.execute(
                select(RoleAssignment.role_id, func.count(RoleAssignment.user_id))
                .where(RoleAssignment.role_id.in_(ids))
                .group_by(RoleAssignment.role_id)
            )
        ).all()
    )
    groups = dict(
        (
            await session.execute(
                select(RoleAssignment.role_id, func.count(RoleAssignment.group_id))
                .where(RoleAssignment.role_id.in_(ids))
                .group_by(RoleAssignment.role_id)
            )
        ).all()
    )
    return [
        RoleOut(
            id=r.id,
            key=r.key,
            name=r.name,
            description=r.description,
            is_system=r.is_system,
            permissions=sorted(grants[r.id]),
            user_count=users.get(r.id, 0),
            group_count=groups.get(r.id, 0),
        )
        for r in roles
    ]


async def _load_role(session: AsyncSession, role_id: uuid.UUID) -> Role:
    role = await session.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rolle nicht gefunden")
    return role


async def _set_grants(session: AsyncSession, role: Role, grants: list[str]) -> None:
    await session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for g in grants:
        session.add(RolePermission(role_id=role.id, permission=g))


@router.get(
    "/roles",
    response_model=list[RoleOut],
    dependencies=[require_any("roles.manage", "users.manage")],
)
async def list_roles(session: Session) -> list[RoleOut]:
    roles = (await session.scalars(select(Role).order_by(Role.is_system.desc(), Role.name))).all()
    return await _role_out(session, list(roles))


@router.get(
    "/roles/{role_id}",
    response_model=RoleOut,
    dependencies=[require_any("roles.manage", "users.manage")],
)
async def get_role(role_id: uuid.UUID, session: Session) -> RoleOut:
    return (await _role_out(session, [await _load_role(session, role_id)]))[0]


async def _free_key(session: AsyncSession, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "rolle"
    key, n = base, 2
    while await session.scalar(select(Role.id).where(Role.key == key)):
        key, n = f"{base}-{n}", n + 1
    return key


@router.post(
    "/roles",
    response_model=RoleOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[MANAGE_ROLES],
)
async def create_role(data: RoleCreate, request: Request, session: Session, auth: Auth) -> RoleOut:
    known = [p.key for p in catalog(request)]
    grants = _check_grants(auth, data.permissions, known)
    role = Role(
        key=await _free_key(session, data.name), name=data.name, description=data.description
    )
    session.add(role)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Rolle existiert bereits") from exc
    await _set_grants(session, role, grants)
    _event(
        session,
        auth,
        "role.created",
        f"Rolle „{role.name}“ angelegt",
        "role",
        role.id,
        {"Rechte": [None, grants]} if grants else None,
    )
    await session.commit()
    return (await _role_out(session, [role]))[0]


@router.patch("/roles/{role_id}", response_model=RoleOut, dependencies=[MANAGE_ROLES])
async def update_role(
    role_id: uuid.UUID, data: RolePatch, request: Request, session: Session, auth: Auth
) -> RoleOut:
    role = await _load_role(session, role_id)
    changes = data.model_dump(exclude_unset=True)
    diff: dict[str, object] = {}
    for key, label in (("name", "Name"), ("description", "Beschreibung")):
        if key in changes and changes[key] is not None and changes[key] != getattr(role, key):
            diff[label] = [getattr(role, key), changes[key]]
    if "permissions" in changes:
        if role.key == ADMIN_ROLE:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Die Rechte des Administrators sind fest"
            )
        known = [p.key for p in catalog(request)]
        new = _check_grants(auth, changes.pop("permissions") or [], known)
        old = (await _role_grants(session, [role.id]))[role.id]
        # Auch Rechte wegnehmen darf nur, wer sie selbst hat
        removed = [g for g in old if g not in new and not _may_grant(auth, g)]
        if removed:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Du kannst nur Rechte ändern, die du selbst hast: " + ", ".join(removed),
            )
        await _set_grants(session, role, new)
        if perm_diff := _set_diff(old, new):
            diff["Rechte"] = perm_diff
    old_name = role.name
    for key, value in changes.items():
        if key == "name" and value is None:
            continue
        setattr(role, key, value)
    if diff:
        _event(session, auth, "role.updated", f"Rolle „{old_name}“ geändert", "role", role.id, diff)
    await session.commit()
    await session.refresh(role)
    return (await _role_out(session, [role]))[0]


@router.delete(
    "/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[MANAGE_ROLES]
)
async def delete_role(role_id: uuid.UUID, session: Session, auth: Auth) -> Response:
    role = await _load_role(session, role_id)
    if role.is_system:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Systemrollen können nicht gelöscht werden"
        )
    await _check_roles_assignable(session, auth, [role.id])
    _event(session, auth, "role.deleted", f"Rolle „{role.name}“ gelöscht", "role", role.id)
    await session.delete(role)
    await ensure_admin_remains(session, auth.tenant_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Gruppen ----------


async def _group_out(session: AsyncSession, groups: list[Group]) -> list[GroupOut]:
    ids = [g.id for g in groups]
    members: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    roles: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if ids:
        for gid, uid in await session.execute(
            select(GroupMember.group_id, GroupMember.user_id).where(GroupMember.group_id.in_(ids))
        ):
            members[gid].append(uid)
        for gid, rid in await session.execute(
            select(RoleAssignment.group_id, RoleAssignment.role_id).where(
                RoleAssignment.group_id.in_(ids)
            )
        ):
            roles[gid].append(rid)
    return [
        GroupOut(
            id=g.id,
            name=g.name,
            description=g.description,
            member_ids=members[g.id],
            role_ids=roles[g.id],
        )
        for g in groups
    ]


async def _load_group(session: AsyncSession, group_id: uuid.UUID) -> Group:
    group = await session.get(Group, group_id)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Gruppe nicht gefunden")
    return group


async def _set_group_links(
    session: AsyncSession,
    auth: AuthContext,
    group: Group,
    member_ids: list[uuid.UUID] | None,
    role_ids: list[uuid.UUID] | None,
) -> dict[str, object]:
    """Mitglieder und Rollen setzen; liefert die Änderungen für das Audit-Log."""
    diff: dict[str, object] = {}
    if member_ids is not None:
        old_members = (
            await session.scalars(
                select(GroupMember.user_id).where(GroupMember.group_id == group.id)
            )
        ).all()
        if d := _set_diff(
            await _user_names(session, old_members), await _user_names(session, member_ids)
        ):
            diff["Mitglieder"] = d
        await _check_members(session, auth, member_ids)
        # Mitglieder einer Gruppe mit Rollen zu ändern heißt, diese Rollen zu vergeben
        current = (
            await session.scalars(
                select(RoleAssignment.role_id).where(RoleAssignment.group_id == group.id)
            )
        ).all()
        await _check_roles_assignable(session, auth, list(current))
        await session.execute(delete(GroupMember).where(GroupMember.group_id == group.id))
        for uid in dict.fromkeys(member_ids):
            session.add(GroupMember(group_id=group.id, user_id=uid))
    if role_ids is not None:
        current = (
            await session.scalars(
                select(RoleAssignment.role_id).where(RoleAssignment.group_id == group.id)
            )
        ).all()
        changed = set(current) ^ set(role_ids)
        await _check_roles_assignable(session, auth, list(changed))
        if d := _set_diff(
            await _role_names(session, current), await _role_names(session, role_ids)
        ):
            diff["Rollen"] = d
        await session.execute(delete(RoleAssignment).where(RoleAssignment.group_id == group.id))
        for rid in dict.fromkeys(role_ids):
            session.add(RoleAssignment(role_id=rid, group_id=group.id))
    return diff


@router.get("/groups", response_model=list[GroupOut], dependencies=[MANAGE_USERS])
async def list_groups(session: Session) -> list[GroupOut]:
    groups = (await session.scalars(select(Group).order_by(Group.name))).all()
    return await _group_out(session, list(groups))


@router.get("/groups/{group_id}", response_model=GroupOut, dependencies=[MANAGE_USERS])
async def get_group(group_id: uuid.UUID, session: Session) -> GroupOut:
    return (await _group_out(session, [await _load_group(session, group_id)]))[0]


@router.post(
    "/groups",
    response_model=GroupOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[MANAGE_ROLES],
)
async def create_group(data: GroupCreate, session: Session, auth: Auth) -> GroupOut:
    group = Group(name=data.name, description=data.description)
    session.add(group)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Eine Gruppe „{data.name}“ gibt es schon"
        ) from exc
    diff = await _set_group_links(session, auth, group, data.member_ids, data.role_ids)
    _event(
        session, auth, "group.created", f"Gruppe „{group.name}“ angelegt", "group", group.id, diff
    )
    await session.commit()
    return (await _group_out(session, [group]))[0]


@router.patch("/groups/{group_id}", response_model=GroupOut, dependencies=[MANAGE_ROLES])
async def update_group(
    group_id: uuid.UUID, data: GroupPatch, session: Session, auth: Auth
) -> GroupOut:
    group = await _load_group(session, group_id)
    changes = data.model_dump(exclude_unset=True)
    diff = await _set_group_links(
        session, auth, group, changes.pop("member_ids", None), changes.pop("role_ids", None)
    )
    old_name = group.name
    for key, label in (("name", "Name"), ("description", "Beschreibung")):
        if changes.get(key) is not None and changes[key] != getattr(group, key):
            diff[label] = [getattr(group, key), changes[key]]
    for key, value in changes.items():
        if key == "name" and value is None:
            continue
        setattr(group, key, value)
    if diff:
        _event(
            session, auth, "group.updated", f"Gruppe „{old_name}“ geändert", "group", group.id, diff
        )
    try:
        await ensure_admin_remains(session, auth.tenant_id)
    except IntegrityError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Eine Gruppe „{group.name}“ gibt es schon"
        ) from exc
    await session.commit()
    await session.refresh(group)
    return (await _group_out(session, [group]))[0]


@router.delete(
    "/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[MANAGE_ROLES]
)
async def delete_group(group_id: uuid.UUID, session: Session, auth: Auth) -> Response:
    group = await _load_group(session, group_id)
    await _set_group_links(session, auth, group, [], [])
    _event(session, auth, "group.deleted", f"Gruppe „{group.name}“ gelöscht", "group", group.id)
    await session.delete(group)
    await ensure_admin_remains(session, auth.tenant_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Zugang eines Benutzers ----------


async def _user_access(session: AsyncSession, auth: AuthContext, user_id: uuid.UUID) -> UserAccess:
    await _check_members(session, auth, [user_id])
    role_ids = (
        await session.scalars(
            select(RoleAssignment.role_id).where(RoleAssignment.user_id == user_id)
        )
    ).all()
    group_ids = (
        await session.scalars(select(GroupMember.group_id).where(GroupMember.user_id == user_id))
    ).all()
    perms = await permissions_for(session, user_id, auth.tenant_id)
    return UserAccess(role_ids=list(role_ids), group_ids=list(group_ids), permissions=sorted(perms))


@router.get("/users/{user_id}", response_model=UserAccess, dependencies=[MANAGE_USERS])
async def get_user_access(user_id: uuid.UUID, session: Session, auth: Auth) -> UserAccess:
    return await _user_access(session, auth, user_id)


@router.put("/users/{user_id}/roles", response_model=UserAccess, dependencies=[MANAGE_USERS])
async def set_user_roles(
    user_id: uuid.UUID, data: UserRolesIn, request: Request, session: Session, auth: Auth
) -> UserAccess:
    await _check_members(session, auth, [user_id])
    current = (
        await session.scalars(
            select(RoleAssignment.role_id).where(RoleAssignment.user_id == user_id)
        )
    ).all()
    await _check_roles_assignable(session, auth, list(set(current) ^ set(data.role_ids)))
    if d := _set_diff(
        await _role_names(session, current), await _role_names(session, data.role_ids)
    ):
        target = await session.get(User, user_id)
        name = target.display_name if target else ""
        _event(
            session,
            auth,
            "user.roles",
            f"Rollen von {name} geändert",
            "user",
            user_id,
            {"Rollen": d},
        )
        if target is not None and target.id != auth.user_id:
            parts = []
            if d["hinzugefügt"]:
                parts.append("Neu: " + ", ".join(d["hinzugefügt"]))
            if d["entfernt"]:
                parts.append("Entfernt: " + ", ".join(d["entfernt"]))
            parts.append(f"Geändert von {auth.display_name}.")
            await notify_security(
                session,
                request.app.state.settings,
                tenant_id=auth.tenant_id,
                user_id=target.id,
                email=target.email,
                user_name=target.display_name,
                change="Rollen geändert",
                details="\n".join(parts),
                at=datetime.now(UTC),
                created_by=auth.user_id,
            )
    await session.execute(delete(RoleAssignment).where(RoleAssignment.user_id == user_id))
    for rid in dict.fromkeys(data.role_ids):
        session.add(RoleAssignment(role_id=rid, user_id=user_id))
    await ensure_admin_remains(session, auth.tenant_id)
    await session.commit()
    return await _user_access(session, auth, user_id)
