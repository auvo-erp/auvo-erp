"""Suche in Aufgaben: Bedingung für die Liste und Treffer der globalen Suche."""

from auvo_erp import core_api
from sqlalchemy import or_, select

from .models import Task


def matches(q: str):
    """Titel, Notiz oder Bezug, z. B. die Angebotsnummer."""
    like = core_api.like_pattern(q)
    return or_(Task.title.ilike(like), Task.note.ilike(like), Task.ref_label.ilike(like))


async def search(session, q: str, limit: int):
    tasks, total = await core_api.search_page(
        session,
        select(Task)
        .where(matches(q))
        .order_by(Task.done_at.is_not(None), Task.due.asc().nulls_last(), Task.id),
        limit,
    )
    names = await core_api.party_names(session, [t.party_id for t in tasks])
    return [
        core_api.SearchHit(
            id=t.id,
            title=t.title,
            path=f"/aufgaben?aufgabe={t.id}",
            subtitle=names.get(t.party_id) or t.ref_label,
            day=t.due,
            status="Erledigt" if t.done_at else "Offen",
        )
        for t in tasks
    ], total
