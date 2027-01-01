"""Fachlogik Aufgaben: Fälligkeit, Wiederholung, Erledigen und Zurücknehmen."""

import calendar
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Task

TZ = ZoneInfo("Europe/Berlin")


class TaskError(ValueError):
    """Fachlicher Fehler mit deutscher Meldung für die Oberfläche."""


def today() -> date:
    return datetime.now(TZ).date()


def _in_months(day: date, months: int, wanted_day: int) -> date:
    years, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    last = calendar.monthrange(years, month + 1)[1]
    return date(years, month + 1, min(wanted_day, last))


def next_due(planned: date, repeat: str, repeat_day: int | None, after: date) -> date:
    """Nächster Termin im Rhythmus nach dem bisherigen und nach dem Tag `after`.
    Verpasste Termine werden übersprungen, nicht nachgeholt."""
    if repeat in ("daily", "weekly"):
        step = 1 if repeat == "daily" else 7
        missed = max((after - planned).days, 0) // step
        return planned + timedelta(days=step * (missed + 1))
    step = 1 if repeat == "monthly" else 12
    wanted = repeat_day or planned.day
    n = 1
    while (day := _in_months(planned, n * step, wanted)) <= after:
        n += 1
    return day


async def due_count(session: AsyncSession) -> int:
    """Heute fällige und überfällige Aufgaben (Zahl im Menü)."""
    return await session.scalar(
        select(func.count()).select_from(Task).where(Task.done_at.is_(None), Task.due <= today())
    )


async def locked(session: AsyncSession, task_id) -> Task | None:
    """Aufgabe zum Ändern; sperrt die Zeile, damit doppeltes Abhaken nicht zwei Termine anlegt."""
    return await session.scalar(
        select(Task)
        .where(Task.id == task_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def finish(session: AsyncSession, task: Task, reason: str | None = None) -> None:
    """Erledigen; bei Wiederholung entsteht der nächste Termin. Schon erledigt: nichts."""
    if task.done_at is not None:
        return
    task.done_at = datetime.now(UTC)
    task.done_reason = reason
    if task.repeat and task.due:
        due = next_due(task.planned or task.due, task.repeat, task.repeat_day, today())
        following = Task(
            title=task.title,
            note=task.note,
            due=due,
            planned=due,
            due_time=task.due_time,
            important=task.important,
            repeat=task.repeat,
            repeat_day=task.repeat_day,
            party_id=task.party_id,
            ref_type=task.ref_type,
            ref_id=task.ref_id,
            ref_label=task.ref_label,
            created_by=task.created_by,
        )
        session.add(following)
        await session.flush()
        task.next_id = following.id


async def reopen(session: AsyncSession, task: Task) -> None:
    """Erledigt zurücknehmen; der dabei entstandene nächste Termin verschwindet wieder."""
    if task.done_at is None:
        return
    if task.next_id is not None:
        following = await locked(session, task.next_id)
        if following is not None:
            if following.done_at is not None:
                raise TaskError("Der nächste Termin dieser Aufgabe ist schon erledigt")
            task.next_id = None
            await session.flush()
            await session.delete(following)
    task.done_at = None
    task.done_reason = None
