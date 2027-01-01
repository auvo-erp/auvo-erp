"""Globale Suche: POST /api/search. POST statt GET, damit Suchbegriffe (Namen, Nummern) nicht in
den Zugriffsprotokollen der Webserver landen."""

import logging
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..access.registry import has_permission
from ..auth.deps import Auth
from ..deps import Session
from ..modules.tenant import active_modules
from ..search import MIN_LENGTH, SEARCHES

log = logging.getLogger(__name__)
router = APIRouter(tags=["Suche"])


class SearchIn(BaseModel):
    q: str = Field(max_length=100)
    limit: int = Field(5, ge=1, le=20, description="Treffer je Gruppe")


class SearchHitOut(BaseModel):
    id: uuid.UUID
    title: str
    path: str
    number: str | None
    subtitle: str | None
    day: date | None
    amount: Decimal | None
    status: str | None
    exact: bool


class SearchGroupOut(BaseModel):
    key: str
    label: str
    list_path: str | None
    total: int
    hits: list[SearchHitOut]


class SearchOut(BaseModel):
    groups: list[SearchGroupOut]
    # Bereiche, deren Suche gescheitert ist; die übrigen Treffer stimmen trotzdem
    failed: list[str]


@router.post("/search", response_model=SearchOut)
async def search(data: SearchIn, session: Session, auth: Auth) -> SearchOut:
    """Treffer aus Kern und aktiven Modulen, je Gruppe nur mit dem passenden Recht. Gruppen mit
    einer genau eingegebenen Nummer stehen vorn."""
    q = data.q.strip()
    # Nullzeichen kann PostgreSQL nicht verarbeiten
    if len(q) < MIN_LENGTH or "\x00" in q:
        return SearchOut(groups=[], failed=[])
    active = await active_modules(session)
    allowed = [
        d
        for d in sorted(SEARCHES.values(), key=lambda d: (d.order, d.label))
        if (d.module is None or d.module in active)
        and has_permission(auth.permissions, d.permission)
    ]
    groups, failed = [], []
    for d in allowed:
        try:
            async with session.begin_nested():  # ein Fehler darf die übrigen nicht stören
                hits, total = await d.fn(session, q, data.limit)
        except Exception as exc:  # noqa: BLE001
            # nur die Art des Fehlers: der Text enthielte den Suchbegriff
            log.error("Suche %s fehlgeschlagen: %s", d.key, type(exc).__name__)
            failed.append(d.label)
            continue
        if not hits:
            continue
        out = [
            SearchHitOut(
                id=h.id,
                title=h.title,
                path=h.path,
                number=h.number,
                subtitle=h.subtitle,
                day=h.day,
                amount=h.amount,
                status=h.status,
                exact=h.exact(q),
            )
            for h in hits
        ]
        groups.append(
            SearchGroupOut(key=d.key, label=d.label, list_path=d.list_path, total=total, hits=out)
        )
    groups.sort(key=lambda g: not any(h.exact for h in g.hits))  # stabil: sonst wie angemeldet
    return SearchOut(groups=groups, failed=failed)
