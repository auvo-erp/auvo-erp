"""Hintergrundaufgaben der Module (seit 0.29).

Module melden mit `ctx.add_job(name, label, every, fn)` eine Funktion an, die der Worker
(`auvo-erp worker`) regelmäßig in jedem Mandanten aufruft, in dem das Modul aktiv ist, z. B.
ein Postfach abholen oder eine Warteschlange abarbeiten. Die Sitzung ist an den Mandanten
gebunden; der Kern schreibt nach dem Lauf fest. Die Funktion darf zwischendurch selbst
festschreiben (z. B. bevor sie Mails auf dem Server verschiebt).

- Fällig ist eine Aufgabe, wenn seit ihrem letzten Start (`module_jobs.started_at`) ihr
  Abstand vergangen ist; das gilt auch über einen Neustart des Workers hinweg.
- Eine Sperre je Mandant und Aufgabe (`pg_try_advisory_lock` auf eigener Verbindung) verhindert
  doppelte Läufe, auch mit zwei Workern.
- Ein Fehler oder eine Zeitüberschreitung betrifft nur diesen Lauf; er steht im Log und in
  `module_jobs.error`, der nächste Lauf kommt nach dem üblichen Abstand.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings

log = logging.getLogger(__name__)

JobFn = Callable[[AsyncSession, Settings], Awaitable[int | None]]
MAX_ERROR = 2000


@dataclass(frozen=True)
class JobDef:
    key: str  # <modul>.<name>
    module: str
    label: str  # z. B. „Postfach abholen“
    every: timedelta
    fn: JobFn
    timeout: timedelta


JOBS: dict[str, JobDef] = {}


def register_job(definition: JobDef) -> None:
    if definition.every < timedelta(minutes=1):
        raise ValueError("Hintergrundaufgaben laufen höchstens einmal je Minute")
    if definition.timeout <= timedelta(0):
        raise ValueError("Zeitlimit muss größer als null sein")
    JOBS[definition.key] = definition


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class JobRun:
    key: str
    tenant: str
    result: int | None = None
    error: str | None = None
    skipped: bool = False  # gesperrt, läuft schon anderswo


async def _due(session: AsyncSession, jobs: list[JobDef], t: datetime) -> list[JobDef]:
    from .models import ModuleJob
    from .tenant import active_modules

    active = await active_modules(session)
    candidates = [j for j in jobs if j.module in active]
    if not candidates:
        return []
    rows = await session.execute(
        select(ModuleJob.job_key, ModuleJob.started_at).where(
            ModuleJob.job_key.in_([j.key for j in candidates])
        )
    )
    last = dict(rows.all())
    return [j for j in candidates if j.key not in last or last[j.key] + j.every <= t]


async def _save(
    session: AsyncSession,
    key: str,
    *,
    started_at: datetime,
    finished_at: datetime | None = None,
    result: int | None = None,
    error: str | None = None,
) -> None:
    """Zeile des Laufs anlegen oder aktualisieren (Upsert, RLS über den gebundenen Mandanten)."""
    await session.execute(
        text(
            "INSERT INTO module_jobs (job_key, started_at, finished_at, result, error, "
            "last_success_at) VALUES (:k, :s, :f, :r, :e, :ok) "
            "ON CONFLICT (tenant_id, job_key) DO UPDATE SET started_at = EXCLUDED.started_at, "
            "finished_at = EXCLUDED.finished_at, result = EXCLUDED.result, "
            "error = EXCLUDED.error, "
            "last_success_at = COALESCE(EXCLUDED.last_success_at, module_jobs.last_success_at)"
        ),
        {
            "k": key,
            "s": started_at,
            "f": finished_at,
            "r": result,
            "e": error[:MAX_ERROR] if error else None,
            "ok": finished_at if finished_at and error is None else None,
        },
    )


async def _run_one(
    sessionmaker: async_sessionmaker,
    settings: Settings,
    job: JobDef,
    tenant_id,
    slug: str,
    t: datetime,
) -> JobRun:
    run = JobRun(job.key, slug)
    # Sperre auf einer fest gehaltenen eigenen Verbindung (nicht über eine Sitzung: die gibt
    # ihre Verbindung beim Festschreiben an den Pool zurück, die Sperre ginge mit)
    engine = sessionmaker.kw["bind"]
    async with engine.connect() as lock_conn:
        lock_key = f"auvo-job:{tenant_id}:{job.key}"
        got = await lock_conn.scalar(
            text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), {"k": lock_key}
        )
        await lock_conn.commit()  # Transaktion beenden, Sperre bleibt (Sitzungsebene)
        if not got:
            run.skipped = True
            return run
        try:
            async with sessionmaker() as session:
                session.info["tenant_id"] = tenant_id
                await _save(session, job.key, started_at=t)
                await session.commit()
            async with sessionmaker() as session:
                session.info["tenant_id"] = tenant_id
                try:
                    run.result = await asyncio.wait_for(
                        job.fn(session, settings), timeout=job.timeout.total_seconds()
                    )
                    await session.commit()
                except TimeoutError:
                    await session.rollback()
                    run.error = f"Zeitlimit überschritten ({int(job.timeout.total_seconds())} s)"
                except Exception as exc:  # noqa: BLE001 – eine Aufgabe darf andere nicht stoppen
                    await session.rollback()
                    log.exception("Aufgabe %s in %s fehlgeschlagen", job.key, slug)
                    run.error = f"{type(exc).__name__}: {exc}"
            if run.error:
                log.error("Aufgabe %s in %s: %s", job.key, slug, run.error)
            async with sessionmaker() as session:
                session.info["tenant_id"] = tenant_id
                await _save(
                    session,
                    job.key,
                    started_at=t,
                    finished_at=now(),
                    result=run.result if isinstance(run.result, int) else None,
                    error=run.error,
                )
                await session.commit()
        finally:
            await lock_conn.execute(
                text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), {"k": lock_key}
            )
            await lock_conn.commit()
    return run


async def run_due_jobs(
    sessionmaker: async_sessionmaker, settings: Settings, t: datetime | None = None
) -> list[JobRun]:
    """Alle fälligen Aufgaben in allen Mandanten (nacheinander). Liefert die Läufe."""
    from ..tenants import Tenant

    if not JOBS:
        return []
    t = t or now()
    jobs = sorted(JOBS.values(), key=lambda j: j.key)
    async with sessionmaker() as session:
        query = select(Tenant.id, Tenant.slug).where(Tenant.archived_at.is_(None))
        tenants = (await session.execute(query)).all()
    runs: list[JobRun] = []
    for tenant_id, slug in tenants:
        async with sessionmaker() as session:
            session.info["tenant_id"] = tenant_id
            due = await _due(session, jobs, t)
        for job in due:
            runs.append(await _run_one(sessionmaker, settings, job, tenant_id, slug, t))
    return runs


async def run_jobs_loop(
    sessionmaker: async_sessionmaker, settings: Settings, stop: asyncio.Event
) -> None:
    """Aufgaben prüfen, bis `stop` gesetzt wird (einmal je `job_poll_seconds`)."""
    if not JOBS:
        log.info("Keine Hintergrundaufgaben von Modulen")
        return
    log.info("Hintergrundaufgaben: %s", ", ".join(sorted(JOBS)))
    while not stop.is_set():
        try:
            await run_due_jobs(sessionmaker, settings)
        except Exception:  # noqa: BLE001
            log.exception("Fehler beim Ausführen der Hintergrundaufgaben")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.job_poll_seconds)
        except TimeoutError:
            pass
