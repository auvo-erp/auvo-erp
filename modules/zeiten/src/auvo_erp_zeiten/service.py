"""Fachlogik Zeiten: Tätigkeiten, Stoppuhr, Dauer."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Activity, TimeEntry

TZ = ZoneInfo("Europe/Berlin")
# Läuft die Uhr länger, wurde sie wohl vergessen: dann zählt die eingegebene Dauer
FORGOTTEN = timedelta(hours=10)

DEFAULT_ACTIVITIES = (
    "Ausführung",  # die erste ist die Vorgabe der Stoppuhr
    "Vorbereitung",
    "Montage",
    "Beratung/Angebot",
    "Fahrzeit",
    "Büro",
)


class TimeError(ValueError):
    """Fachlicher Fehler mit deutscher Meldung für die Oberfläche."""


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return datetime.now(TZ).date()


def duration(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d} h"


def at(day: date, start: time | None) -> datetime | None:
    """Uhrzeit an diesem Tag in deutscher Zeit."""
    return datetime.combine(day, start, TZ) if start else None


async def activities(session: AsyncSession) -> list[Activity]:
    """Alle Tätigkeiten; beim ersten Aufruf im Mandanten entstehen die üblichen."""
    stmt = select(Activity).order_by(Activity.position, Activity.name)
    found = list(await session.scalars(stmt))
    if found:
        return found
    await session.execute(
        insert(Activity)
        .values(
            [
                {"id": uuid.uuid4(), "name": n, "position": i}
                for i, n in enumerate(DEFAULT_ACTIVITIES)
            ]
        )
        .on_conflict_do_nothing()
    )
    await session.commit()
    return list(await session.scalars(stmt))


async def usual_activity(
    session: AsyncSession, user_id: uuid.UUID, order_id: uuid.UUID | None
) -> uuid.UUID:
    """Vorgabe für die Uhr: zuletzt an diesem Auftrag benutzt, sonst zuletzt überhaupt."""
    choices = [a.id for a in await activities(session) if a.active]
    recent = (
        select(TimeEntry.activity_id)
        .where(TimeEntry.user_id == user_id, TimeEntry.activity_id.in_(choices))
        .order_by(TimeEntry.created_at.desc())
        .limit(1)
    )
    found = None
    if order_id is not None:
        found = await session.scalar(recent.where(TimeEntry.order_id == order_id))
    return found or await session.scalar(recent) or choices[0]


async def running(
    session: AsyncSession, user_id: uuid.UUID, *, lock: bool = False
) -> TimeEntry | None:
    stmt = select(TimeEntry).where(TimeEntry.user_id == user_id, TimeEntry.minutes.is_(None))
    if lock:  # doppeltes Stoppen darf die Dauer nicht zweimal setzen
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(stmt)


def stop(entry: TimeEntry, minutes: int | None, rate, at_time: datetime | None = None) -> None:
    """Uhr anhalten, minutengenau und mindestens eine Minute."""
    elapsed = (at_time or now()) - entry.started_at
    if minutes is None:
        if elapsed > FORGOTTEN:
            raise TimeError(
                "Die Uhr läuft seit über 10 Stunden. Bitte die richtige Dauer eintragen."
            )
        minutes = max(round(elapsed.total_seconds() / 60), 1)
    entry.minutes = minutes
    entry.hourly_rate = rate


async def minutes_by_order(
    session: AsyncSession, order_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(TimeEntry.order_id, func.sum(TimeEntry.minutes))
        .where(TimeEntry.order_id.in_(order_ids), TimeEntry.minutes.is_not(None))
        .group_by(TimeEntry.order_id)
    )
    return dict(rows.all())
