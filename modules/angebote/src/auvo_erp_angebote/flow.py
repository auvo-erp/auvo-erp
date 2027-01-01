"""Angebote im Belegfluss (seit 0.75): alle Fassungen, die ältere vor der neueren; offene Enden."""

from datetime import timedelta

from auvo_erp import core_api
from sqlalchemy import func, select

from . import service
from .models import Quote
from .search import STATUS

KIND = "angebote.quote"
TONE = {"open": "info", "accepted": "good", "declined": "cancelled", "replaced": "cancelled"}


async def load(session, ids) -> list[core_api.FlowDoc]:
    return await _docs(session, list(await session.scalars(select(Quote).where(Quote.id.in_(ids)))))


async def _docs(session, quotes) -> list[core_api.FlowDoc]:
    names = await core_api.party_names(session, [q.party_id for q in quotes])
    out = []
    for q in quotes:
        expired = service.expired(q)
        out.append(
            core_api.FlowDoc(
                kind=KIND,
                id=q.id,
                label="Angebot" + (f" (Version {q.version})" if q.version > 1 else ""),
                path=f"/angebote/{q.id}",
                number=q.number,
                subtitle=" · ".join(x for x in (names.get(q.party_id), q.subject) if x),
                day=q.quote_date,
                amount=q.total_gross,
                status="Abgelaufen" if expired else STATUS[q.status],
                tone="warn" if expired else TONE.get(q.status, "neutral"),
                state=q.status,
                void=q.status == "replaced",
            )
        )
    return out


async def up(session, refs) -> set:
    rows = await session.scalars(
        select(Quote.replaces_id).where(
            Quote.id.in_(refs.get(KIND, ())), Quote.replaces_id.is_not(None)
        )
    )
    return {(KIND, i) for i in rows}


async def down(session, refs) -> set:
    rows = await session.scalars(select(Quote.id).where(Quote.replaces_id.in_(refs.get(KIND, ()))))
    return {(KIND, i) for i in rows}


# ---------- Offene Enden ----------


async def old_drafts(session, scope: core_api.OpenEndScope):
    """Angebotsentwürfe, die seit über einer Woche liegen (seit 0.78)."""
    created = func.date(Quote.created_at)
    stmt = select(Quote).where(
        Quote.status == "draft",
        created < service.today() - timedelta(days=core_api.STALE_DAYS),
    )
    stmt = scope.filter(stmt, Quote.id, created).order_by(Quote.created_at, Quote.id)
    rows, total = await core_api.search_page(session, stmt, scope.limit)
    return await _docs(session, rows), total


async def undecided(session, scope: core_api.OpenEndScope):
    """Angebote, die seit über einer Woche abgelaufen und weder angenommen noch abgelehnt sind
    (seit 0.78)."""
    stmt = select(Quote).where(
        Quote.status == "open",
        Quote.valid_until < service.today() - timedelta(days=core_api.STALE_DAYS),
    )
    stmt = scope.filter(stmt, Quote.id, Quote.quote_date).order_by(Quote.valid_until, Quote.id)
    rows, total = await core_api.search_page(session, stmt, scope.limit)
    return await _docs(session, rows), total
