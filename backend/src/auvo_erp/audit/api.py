"""Audit-Log lesen: /api/audit (nur im eigenen Mandanten, Recht audit.view)."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from ..access.deps import require
from ..deps import Session
from .models import AuditEntry

router = APIRouter(prefix="/audit", tags=["Audit-Log"])


class AuditItem(BaseModel):
    id: uuid.UUID
    occurred_at: datetime
    category: str
    action: str
    actor_id: uuid.UUID | None
    actor_label: str | None
    entity_type: str | None
    entity_id: str | None
    summary: str
    changes: dict | None
    ip: str | None


class AuditList(BaseModel):
    items: list[AuditItem]
    total: int
    limit: int
    offset: int


@router.get("", response_model=AuditList, dependencies=[require("audit.view")])
async def list_entries(
    session: Session,
    category: Literal["login", "access", "data"] | None = None,
    q: str | None = Query(default=None, max_length=100),
    entity_type: str | None = Query(default=None, max_length=50),
    entity_id: str | None = Query(default=None, max_length=64),
    actor_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AuditList:
    """Einträge, neueste zuerst. Suche in Zusammenfassung, Aktion und Benutzer."""
    stmt = select(AuditEntry)
    if category:
        stmt = stmt.where(AuditEntry.category == category)
    if entity_type:
        stmt = stmt.where(AuditEntry.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditEntry.entity_id == entity_id)
    if actor_id:
        stmt = stmt.where(AuditEntry.actor_id == actor_id)
    if since:
        stmt = stmt.where(AuditEntry.occurred_at >= since)
    if until:
        stmt = stmt.where(AuditEntry.occurred_at < until)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                AuditEntry.summary.ilike(pattern),
                AuditEntry.action.ilike(pattern),
                AuditEntry.actor_label.ilike(pattern),
            )
        )
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = await session.scalars(
        stmt.order_by(AuditEntry.occurred_at.desc(), AuditEntry.id).limit(limit).offset(offset)
    )
    return AuditList(
        items=[AuditItem.model_validate(r, from_attributes=True) for r in rows],
        total=total or 0,
        limit=limit,
        offset=offset,
    )
