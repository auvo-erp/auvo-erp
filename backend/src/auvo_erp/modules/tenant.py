"""Module je Mandant aktivieren und deaktivieren.

Installiert ist ein Modul für den ganzen Server (Paket, Migrationen, Routen). Ob es in einem
Mandanten genutzt werden kann, steht in `tenant_modules`: ohne Zeile ist es nicht aktiv.
Routen eines inaktiven Moduls antworten im Mandanten mit 404, Menü, Rechte-Katalog,
Nummernkreise, Belegarten und Objekte für eigene Felder blenden es aus; die Daten bleiben.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import TenantModule
from .registry import LoadedModule

_CACHE = "auvo_active_modules"


class ModuleChangeError(Exception):
    """Änderung nicht möglich (Meldung auf Deutsch, für 409 bzw. die Kommandozeile)."""


async def active_modules(session: AsyncSession) -> frozenset[str]:
    """IDs der im Mandanten der Sitzung aktiven Module (je Sitzung zwischengespeichert)."""
    cached = session.info.get(_CACHE)
    if cached is None:
        rows = await session.scalars(select(TenantModule.module_id).where(TenantModule.active))
        cached = frozenset(rows.all())
        session.info[_CACHE] = cached
    return cached


async def active_modules_of(session: AsyncSession, tenant_id: uuid.UUID) -> frozenset[str]:
    """Wie `active_modules`, aber für eine Sitzung ohne Mandant (z. B. /api/auth/me)."""
    bound = session.info.get("tenant_id")
    await session.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)}
    )
    try:
        rows = await session.scalars(select(TenantModule.module_id).where(TenantModule.active))
        return frozenset(rows.all())
    finally:
        await session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(bound or "")}
        )


def visible(key: str, active: Iterable[str]) -> bool:
    """Anmeldung (Nummernkreis, Belegart, Feldobjekt, Recht) sichtbar? Kern-Schlüssel haben
    keinen Punkt; Schlüssel der Module beginnen mit `<modul>.`."""
    return "." not in key or key.split(".", 1)[0] in set(active)


def _manifests(modules: Iterable[LoadedModule]) -> dict[str, LoadedModule]:
    return {m.key: m for m in modules if m.manifest is not None}


def _depends(known: dict[str, LoadedModule], key: str) -> list[str]:
    """Abhängigkeiten eines Moduls; ein ersetztes Modul steht für das ersetzende (seit 0.36)."""
    replaced = {
        old: m.key
        for m in known.values()
        if m.status == "active" and m.manifest is not None
        for old in m.manifest.replaces
    }
    mod = known.get(key)
    return [replaced.get(d, d) for d in (mod.manifest.depends if mod and mod.manifest else [])]


def requirements(modules: Iterable[LoadedModule], key: str) -> list[str]:
    """Alle Module, die `key` direkt oder indirekt braucht (ohne `key`), Abhängigkeiten zuerst."""
    known = _manifests(modules)
    result: list[str] = []

    def visit(k: str) -> None:
        for dep in _depends(known, k):
            if dep not in result and dep != key:
                visit(dep)
                result.append(dep)

    visit(key)
    return result


def dependents(modules: Iterable[LoadedModule], key: str) -> list[str]:
    """Alle installierten Module, die `key` direkt oder indirekt brauchen."""
    known = _manifests(modules)
    result: list[str] = []
    todo = [key]
    while todo:
        current = todo.pop()
        for k in known:
            if current in _depends(known, k) and k not in result and k != key:
                result.append(k)
                todo.append(k)
    return sorted(result)


@dataclass
class ModuleChange:
    applied: bool
    # weitere Module, die mit ein- bzw. ausgeschaltet werden (oder würden)
    also: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)


def name_of(modules: Iterable[LoadedModule], key: str) -> str:
    mod = _manifests(modules).get(key)
    return mod.manifest.name if mod and mod.manifest else key


async def set_module_active(
    session: AsyncSession,
    modules: list[LoadedModule],
    key: str,
    active: bool,
    *,
    confirm: bool,
    user_id: uuid.UUID | None = None,
) -> ModuleChange:
    """Modul im Mandanten der Sitzung ein- oder ausschalten (ohne Commit).

    Einschalten nimmt fehlende Abhängigkeiten mit, Ausschalten abhängige Module. Betrifft das
    weitere Module und ist `confirm` nicht gesetzt, ändert sich nichts: `applied=False` und
    `also` nennt sie. Protokolliert im Audit-Log.
    """
    from ..audit.service import record

    loaded = {m.key: m for m in modules}
    mod = loaded.get(key)
    if mod is None or mod.manifest is None:
        raise ModuleChangeError(f"Modul „{key}“ ist nicht installiert")
    current = await active_modules(session)
    if active:
        targets = [k for k in [*requirements(modules, key), key] if k not in current]
        for k in targets:
            dep = loaded.get(k)
            if dep is None:
                raise ModuleChangeError(f"Benötigtes Modul „{k}“ ist nicht installiert")
            if dep.status != "active":
                raise ModuleChangeError(
                    f"Modul „{name_of(modules, k)}“ kann nicht aktiviert werden: {dep.reason}"
                )
    else:
        targets = [k for k in [key, *dependents(modules, key)] if k in current]
    also = [k for k in targets if k != key]
    if also and not confirm:
        return ModuleChange(applied=False, also=also)
    if not targets:
        return ModuleChange(applied=True)

    for k in targets:
        await session.execute(
            insert(TenantModule)
            .values(module_id=k, active=active, changed_by=user_id)
            .on_conflict_do_update(
                index_elements=["tenant_id", "module_id"],
                set_={"active": active, "changed_by": user_id, "changed_at": text("now()")},
            )
        )
    session.info.pop(_CACHE, None)
    verb = "aktiviert" if active else "deaktiviert"
    others = ", ".join(name_of(modules, k) for k in also)
    record(
        session,
        tenant_id=session.info.get("tenant_id"),
        category="access",
        action=f"module.{'activated' if active else 'deactivated'}",
        summary=f"Modul „{name_of(modules, key)}“ {verb}" + (f" (mit {others})" if others else ""),
        entity_type="module",
        entity_id=key,
        changes={
            "aktiv": [not active, active],
            "module": ", ".join(name_of(modules, k) for k in targets),
        },
    )
    return ModuleChange(applied=True, also=also, changed=targets)
