"""Aufräumen nach Aufbewahrungsfristen für Module (seit 0.24).

Module melden mit `ctx.add_purge(name, label, fn)` eine Funktion an, die in einem Mandanten
löscht, was seine Frist überschritten hat, und die Anzahl liefert. `auvo-erp purge` ruft sie
für jeden Mandanten auf (auch wo das Modul abgeschaltet ist: die Daten liegen dort weiter),
als Tabelleneigentümerin, jede in eigener Transaktion. Ein Fehler betrifft nur diesen Lauf.
Fristen sind Einstellungen des Moduls (`ctx.add_settings`), nicht fest im Code.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings

log = logging.getLogger(__name__)

PurgeFn = Callable[[AsyncSession, Settings], Awaitable[int]]


@dataclass(frozen=True)
class PurgeDef:
    key: str  # <modul>.<name>
    module: str
    label: str  # z. B. „Bankbuchungen“
    fn: PurgeFn


PURGES: dict[str, PurgeDef] = {}


def register_purge(definition: PurgeDef) -> None:
    PURGES[definition.key] = definition


def retention_cutoff(years: int, today: date | None = None) -> date:
    """Stichtag für Fristen, die mit dem Ende des Kalenderjahres beginnen (§ 147 Abs. 4 AO,
    § 257 Abs. 5 HGB): Was vor diesem Tag entstand, darf weg. 2026 mit 8 Jahren: 1.1.2018,
    also alles aus 2017 und früher (dessen Frist Ende 2025 ablief)."""
    if years < 1:
        raise ValueError("Frist muss mindestens ein Jahr sein")
    year = (today or datetime.now().date()).year
    return date(year - years, 1, 1)


@dataclass
class PurgeResult:
    key: str
    label: str
    tenant: str
    count: int = 0
    error: str | None = None


async def run_purges(
    sessionmaker: async_sessionmaker, settings: Settings, *, dry_run: bool = False
) -> list[PurgeResult]:
    """Alle angemeldeten Aufräumläufe in allen Mandanten. Probelauf: zählen, zurückrollen."""
    from ..audit.service import record
    from ..tenants import Tenant

    async with sessionmaker() as session:
        tenants = (await session.execute(select(Tenant.id, Tenant.slug))).all()
    results: list[PurgeResult] = []
    for definition in sorted(PURGES.values(), key=lambda d: d.key):
        for tenant_id, slug in tenants:
            result = PurgeResult(definition.key, definition.label, slug)
            results.append(result)
            async with sessionmaker() as session:
                session.info["tenant_id"] = tenant_id
                try:
                    result.count = await definition.fn(session, settings)
                    if dry_run:
                        await session.rollback()
                        continue
                    if result.count:
                        record(
                            session,
                            tenant_id=uuid.UUID(str(tenant_id)),
                            category="data",
                            action="purge",
                            summary=f"Aufbewahrungsfrist abgelaufen: {result.count} "
                            f"{definition.label} gelöscht",
                            entity_type=definition.key,
                        )
                    await session.commit()
                except Exception as exc:  # noqa: BLE001 – ein Modul darf die anderen nicht stoppen
                    await session.rollback()
                    log.exception("Aufräumen %s in %s fehlgeschlagen", definition.key, slug)
                    result.count = 0
                    result.error = f"{type(exc).__name__}: {exc}"
    return results
