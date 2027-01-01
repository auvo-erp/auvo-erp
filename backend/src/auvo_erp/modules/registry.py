"""Module finden, prüfen, in Abhängigkeitsreihenfolge bringen und aktivieren."""

import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Literal

from sqlalchemy.orm import configure_mappers

from ..access.registry import RESERVED_PREFIXES
from ..db import Base
from .base import AuvoModule, ModuleContext
from .manifest import ModuleManifest

log = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "auvo_erp.modules"

Status = Literal["active", "disabled", "error"]
Candidate = tuple[str, Callable[[], type[AuvoModule]]]


@dataclass
class LoadedModule:
    key: str  # Modul-ID, bei Ladefehlern der Name des Entry Points
    status: Status
    manifest: ModuleManifest | None = None
    instance: AuvoModule | None = None
    reason: str | None = None


def discover() -> list[Candidate]:
    """Alle installierten Module über Entry Points finden (noch nicht importieren)."""
    return [(ep.name, ep.load) for ep in entry_points(group=ENTRY_POINT_GROUP)]


def load_modules(
    candidates: Iterable[Candidate], core_version: str, disabled: set[str] | None = None
) -> list[LoadedModule]:
    """Lädt Module und entscheidet, welche aktiv werden dürfen.

    Gibt die Liste in Aktivierungsreihenfolge zurück (Abhängigkeiten zuerst).
    Ein fehlerhaftes Modul wird markiert, bringt aber den Kern nicht zum Absturz.
    """
    disabled = disabled or set()
    result: dict[str, LoadedModule] = {}

    for name, loader in candidates:
        try:
            cls = loader()
            if not (isinstance(cls, type) and issubclass(cls, AuvoModule)):
                raise TypeError("Entry Point zeigt nicht auf eine AuvoModule-Klasse")
            manifest = cls.manifest
            instance = cls()
        except Exception as exc:  # noqa: BLE001 – jedes Modul darf scheitern
            log.exception("Modul %s konnte nicht geladen werden", name)
            result[name] = LoadedModule(key=name, status="error", reason=f"Ladefehler: {exc}")
            continue

        key = manifest.id
        if key in RESERVED_PREFIXES:
            result[key] = LoadedModule(
                key=key,
                status="error",
                manifest=manifest,
                reason="Modul-ID ist dem Kern vorbehalten",
            )
            continue
        if key in result:
            result[key] = LoadedModule(
                key=key, status="error", manifest=manifest, reason="Modul-ID doppelt vorhanden"
            )
            continue
        if key in disabled:
            result[key] = LoadedModule(
                key=key,
                status="disabled",
                manifest=manifest,
                reason="In den Einstellungen abgeschaltet",
            )
            continue
        if not manifest.supports_core(core_version):
            result[key] = LoadedModule(
                key=key,
                status="error",
                manifest=manifest,
                reason=f"Benötigt Kern {manifest.core}, installiert ist {core_version}",
            )
            continue
        result[key] = LoadedModule(key=key, status="active", manifest=manifest, instance=instance)

    # Ersetzte Module (seit 0.36) nicht mehr laden, auch wenn das alte Paket noch installiert ist
    replaced_by: dict[str, str] = {}
    for mod in list(result.values()):
        if mod.status != "active" or mod.manifest is None:
            continue
        for old in mod.manifest.replaces:
            if old in replaced_by:
                mod.status = "error"
                mod.instance = None
                mod.reason = f"Modul {old} wird schon von {replaced_by[old]} ersetzt"
                break
        else:
            for old in mod.manifest.replaces:
                replaced_by[old] = mod.key
    for old, new in replaced_by.items():
        if old in result and result[old].status != "error" and result[new].status == "active":
            result[old].status = "disabled"
            result[old].instance = None
            result[old].reason = f"Ersetzt durch {new}; das Paket kann deinstalliert werden"

    # Abhängigkeiten prüfen, bis sich nichts mehr ändert (Ausfälle setzen sich fort)
    changed = True
    while changed:
        changed = False
        for mod in result.values():
            if mod.status != "active" or mod.manifest is None:
                continue
            # Abhängigkeit von einem ersetzten Modul erfüllt das ersetzende
            deps = [replaced_by.get(d, d) for d in mod.manifest.depends]
            missing = [d for d in deps if d not in result or result[d].status != "active"]
            if missing:
                mod.status = "disabled"
                mod.instance = None
                mod.reason = "Fehlende oder inaktive Abhängigkeit: " + ", ".join(missing)
                changed = True

    return _order(result)


def _order(mods: dict[str, LoadedModule]) -> list[LoadedModule]:
    """Aktive Module topologisch sortieren; Zyklen werden als Fehler markiert."""
    ordered: list[LoadedModule] = []
    state: dict[str, str] = {}  # "visiting" | "done"

    def visit(key: str, path: list[str]) -> bool:
        if state.get(key) == "done":
            return True
        if state.get(key) == "visiting":
            cycle = path[path.index(key) :] + [key]
            for k in cycle[:-1]:
                mods[k].status = "error"
                mods[k].instance = None
                mods[k].reason = "Zyklische Abhängigkeit: " + " → ".join(cycle)
            return False
        state[key] = "visiting"
        ok = True
        for dep in mods[key].manifest.depends:  # type: ignore[union-attr]
            dep = _replacer(mods, dep)
            ok = visit(dep, path + [key]) and ok
        state[key] = "done"
        if ok and mods[key].status == "active":
            ordered.append(mods[key])
        return ok and mods[key].status == "active"

    for key, mod in mods.items():
        if mod.status == "active":
            visit(key, [])

    # Module, die durch einen Zyklus ausgefallen sind, wieder herausnehmen
    ordered = [m for m in ordered if m.status == "active"]
    rest = [m for m in mods.values() if m not in ordered]
    return ordered + rest


def _replacer(mods: dict[str, LoadedModule], module_id: str) -> str:
    """Aktives Modul, das `module_id` ersetzt, sonst `module_id` selbst."""
    for m in mods.values():
        if m.status == "active" and m.manifest is not None and module_id in m.manifest.replaces:
            return m.key
    return module_id


def _forget_module_registrations() -> None:
    """Anmeldungen früherer Modul-Läufe entfernen (Schlüssel der Module enthalten einen Punkt).

    Nummernkreise, Belegarten und Objekte für eigene Felder liegen in globalen Tabellen; ohne
    das blieben sie nach einer neuen App ohne das Modul (abgeschaltet, Tests) sichtbar.
    """
    from ..documents.kinds import KINDS
    from ..fields.schemas import ENTITIES
    from ..imports.registry import IMPORTS
    from ..tenants.numbers import RANGES

    for key in [k for k, d in IMPORTS.items() if d.module is not None]:
        del IMPORTS[key]
    for table in (KINDS, ENTITIES, RANGES):
        for key in [k for k in table if "." in k]:
            del table[key]
    from .settings import SETTINGS

    SETTINGS.clear()
    from ..auth.mfa import MODULE_MFA_PERMISSIONS

    MODULE_MFA_PERMISSIONS.clear()
    from .purge import PURGES

    PURGES.clear()
    from .jobs import JOBS

    JOBS.clear()
    from ..privacy.sources import forget_modules

    forget_modules()
    from .commands import COMMANDS

    COMMANDS.clear()


def activate(modules: list[LoadedModule], ctx: ModuleContext) -> None:
    """Aktive Module in Reihenfolge registrieren. Ein Fehler betrifft nur das eine Modul."""
    _forget_module_registrations()
    for mod in modules:
        if mod.status != "active" or mod.instance is None:
            continue
        ctx._current = mod.key
        try:
            mod.instance.register(ctx)
        except Exception as exc:  # noqa: BLE001
            log.exception("Modul %s konnte nicht aktiviert werden", mod.key)
            mod.status = "error"
            mod.reason = f"Fehler beim Aktivieren: {exc}"
        finally:
            ctx._current = None
    check_model_classes(modules)


CORE = "Kern"


def duplicate_model_classes(
    classes: Iterable[type], owner: Callable[[type], str | None], order: list[str]
) -> dict[str, str]:
    """Modellklassen, deren Name schon ein anderer Teil (Kern oder früheres Modul) vergeben hat.

    Gibt je betroffenem Modul den Grund zurück. Klassen ohne Besitzer (`owner` → None, z. B.
    aus Modulen, die gerade nicht geladen sind) zählen nicht. Das erste Vorkommen in `order`
    behält den Namen, alle späteren gelten als Fehler.
    """
    by_name: dict[str, set[str]] = defaultdict(set)
    for cls in classes:
        who = owner(cls)
        if who is not None:
            by_name[cls.__name__].add(who)
    reasons: dict[str, list[str]] = defaultdict(list)
    for name, owners in sorted(by_name.items()):
        if len(owners) < 2:
            continue
        first, *later = sorted(owners, key=order.index)
        for who in later:
            reasons[who].append(f"„{name}“ (schon in {first})")
    return {
        who: "Modellklasse gibt es schon: "
        + ", ".join(names)
        + ". Gleiche Klassennamen machen Beziehungen mehrdeutig, dann scheitert jede "
        "Datenbankabfrage. Klasse im Modul umbenennen."
        for who, names in reasons.items()
    }


def check_model_classes(modules: list[LoadedModule]) -> None:
    """Gleiche Modellklassen in Kern und aktiven Modulen melden und die Mapper gleich beim Start
    einrichten, damit Fehler im Log stehen statt erst bei der ersten Abfrage (500)."""
    active = [m for m in modules if m.status == "active" and m.instance is not None]
    package = {type(m.instance).__module__.split(".")[0]: m.key for m in active}
    package["auvo_erp"] = CORE

    def owner(cls: type) -> str | None:
        return package.get(cls.__module__.split(".")[0])

    classes = [mapper.class_ for mapper in Base.registry.mappers]
    found = duplicate_model_classes(classes, owner, [CORE, *(m.key for m in active)])
    for mod in active:
        if mod.key in found:
            log.error("Modul %s: %s", mod.key, found[mod.key])
            mod.status = "error"
            mod.reason = found[mod.key]
    try:
        configure_mappers()
    except Exception:  # noqa: BLE001 – Kern startet trotzdem, der Fehler steht im Log
        log.exception("Datenbankmodelle lassen sich nicht einrichten (Modul prüfen)")
