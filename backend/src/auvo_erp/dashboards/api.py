"""/api/dashboard: eigenes Dashboard und Vorlagen je Rolle.

Eigenes Dashboard: jeder Angemeldete (`AUTH_ONLY_ROUTES`), kein Audit-Log (nur Darstellung).
Vorlagen: Recht `settings.manage`, Änderungen im Audit-Log. Ohne eigenes Layout gilt die
Vorlage der ersten Rolle des Benutzers (Systemrollen in der Reihenfolge von `SYSTEM_ROLES`,
dann eigene Rollen nach Namen), sonst die Standardauswahl des Frontends (`source="default"`).
Seit 0.40 je Bereich: `?area=verkauf` (ohne Angabe das Haupt-Dashboard `main`).
"""

import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import delete, select

from ..access.deps import require
from ..access.models import Role
from ..access.service import SYSTEM_ROLES, assigned_role_ids
from ..audit.service import record
from ..auth.deps import Auth
from ..deps import Session
from ..modules.base import MENU_GROUPS
from .models import AREAS, Dashboard
from .schemas import DashboardIn, DashboardOut, TemplateInfo, WidgetItem

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])
MANAGE = require("settings.manage")
Area = Literal[AREAS]  # type: ignore[valid-type]


def role_order(role: Role) -> tuple[int, str]:
    keys = list(SYSTEM_ROLES)
    rank = keys.index(role.key) if role.is_system and role.key in keys else len(keys)
    return rank, role.name.lower()


def _area_label(area: str) -> str:
    """„ (Verkauf)“ für Bereiche, leer beim Haupt-Dashboard."""
    return f" ({MENU_GROUPS[area][0]})" if area in MENU_GROUPS else ""


def _items(d: Dashboard) -> list[WidgetItem]:
    # gespeicherte Layouts sind geprüft; fehlerhafte Einträge (ältere Form) still auslassen
    out = []
    for raw in d.items:
        try:
            out.append(WidgetItem.model_validate(raw))
        except ValueError:
            continue
    return out


async def _own(session, user_id: uuid.UUID, area: str) -> Dashboard | None:
    return await session.scalar(
        select(Dashboard).where(Dashboard.user_id == user_id, Dashboard.area == area)
    )


async def _template(session, role_id: uuid.UUID, area: str) -> Dashboard | None:
    return await session.scalar(
        select(Dashboard).where(Dashboard.role_id == role_id, Dashboard.area == area)
    )


async def _role(session, role_id: uuid.UUID) -> Role:
    role = await session.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rolle nicht gefunden")
    return role


async def effective(session, user_id: uuid.UUID, area: str = "main") -> DashboardOut:
    own = await _own(session, user_id, area)
    if own is not None:
        return DashboardOut(items=_items(own), source="user")
    rows = (
        await session.execute(
            select(Dashboard, Role)
            .join(Role, Role.id == Dashboard.role_id)
            .where(Dashboard.role_id.in_(assigned_role_ids(user_id)), Dashboard.area == area)
        )
    ).all()
    if rows:
        tpl, role = min(rows, key=lambda r: role_order(r[1]))
        return DashboardOut(items=_items(tpl), source="role", role_name=role.name)
    return DashboardOut(items=[], source="default")


@router.get("", response_model=DashboardOut)
async def get_dashboard(auth: Auth, session: Session, area: Area = "main") -> DashboardOut:
    """Eigenes Dashboard, sonst die Vorlage einer Rolle, sonst die Standardauswahl."""
    return await effective(session, auth.user_id, area)


@router.put("", response_model=DashboardOut)
async def put_dashboard(
    body: DashboardIn, auth: Auth, session: Session, area: Area = "main"
) -> DashboardOut:
    items = [i.model_dump() for i in body.items]
    own = await _own(session, auth.user_id, area)
    if own is None:
        session.add(
            Dashboard(user_id=auth.user_id, area=area, items=items, updated_by=auth.user_id)
        )
    else:
        own.items = items
        own.updated_by = auth.user_id
    await session.commit()
    return DashboardOut(items=body.items, source="user")


@router.delete("", response_model=DashboardOut)
async def reset_dashboard(auth: Auth, session: Session, area: Area = "main") -> DashboardOut:
    """Eigenes Layout löschen: danach gilt wieder die Vorlage."""
    await session.execute(
        delete(Dashboard).where(Dashboard.user_id == auth.user_id, Dashboard.area == area)
    )
    await session.commit()
    return await effective(session, auth.user_id, area)


@router.get("/templates", response_model=list[TemplateInfo], dependencies=[MANAGE])
async def list_templates(session: Session) -> list[TemplateInfo]:
    roles = (await session.scalars(select(Role))).all()
    areas: dict[uuid.UUID, list[str]] = {}
    rows = await session.execute(
        select(Dashboard.role_id, Dashboard.area).where(Dashboard.role_id.is_not(None))
    )
    for role_id, area in rows:
        areas.setdefault(role_id, []).append(area)
    return [
        TemplateInfo(
            role_id=str(r.id),
            role_name=r.name,
            has_template=r.id in areas,
            areas=sorted(areas.get(r.id, []), key=AREAS.index),
        )
        for r in sorted(roles, key=role_order)
    ]


@router.get("/templates/{role_id}", response_model=DashboardOut, dependencies=[MANAGE])
async def get_template(role_id: uuid.UUID, session: Session, area: Area = "main") -> DashboardOut:
    role = await _role(session, role_id)
    tpl = await _template(session, role_id, area)
    if tpl is None:
        return DashboardOut(items=[], source="default", role_name=role.name)
    return DashboardOut(items=_items(tpl), source="role", role_name=role.name)


@router.put("/templates/{role_id}", response_model=DashboardOut, dependencies=[MANAGE])
async def put_template(
    role_id: uuid.UUID, body: DashboardIn, auth: Auth, session: Session, area: Area = "main"
) -> DashboardOut:
    role = await _role(session, role_id)
    items = [i.model_dump() for i in body.items]
    tpl = await _template(session, role_id, area)
    if tpl is None:
        session.add(Dashboard(role_id=role_id, area=area, items=items, updated_by=auth.user_id))
    else:
        tpl.items = items
        tpl.updated_by = auth.user_id
    record(
        session,
        tenant_id=auth.tenant_id,
        category="data",
        action="dashboard.template.save",
        summary=f"Dashboard-Vorlage{_area_label(area)} für „{role.name}“ gespeichert"
        f" ({len(items)} Widgets)",
        entity_type="role",
        entity_id=role_id,
        changes={"area": area, "widgets": [i["widget"] for i in items]},
    )
    await session.commit()
    return DashboardOut(items=body.items, source="role", role_name=role.name)


@router.delete(
    "/templates/{role_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[MANAGE]
)
async def delete_template(
    role_id: uuid.UUID, auth: Auth, session: Session, area: Area = "main"
) -> Response:
    role = await _role(session, role_id)
    result = await session.execute(
        delete(Dashboard).where(Dashboard.role_id == role_id, Dashboard.area == area)
    )
    if result.rowcount:
        record(
            session,
            tenant_id=auth.tenant_id,
            category="data",
            action="dashboard.template.delete",
            summary=f"Dashboard-Vorlage{_area_label(area)} für „{role.name}“ entfernt",
            entity_type="role",
            entity_id=role_id,
        )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
