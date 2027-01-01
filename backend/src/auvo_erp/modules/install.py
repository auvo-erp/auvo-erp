"""Module auf dem Server installieren und entfernen (`auvo-erp modules install|uninstall`).

Installieren: Paket in die Umgebung des Kerns laden, Manifest und Abhängigkeiten prüfen
(passt etwas nicht, wird das Paket wieder entfernt), migrieren, Frontend-Teile kopieren.
Danach ist das Modul in keinem Mandanten aktiv, bis die Verwaltung es einschaltet.

Entfernen: nur, wenn kein Mandant es nutzt und kein installiertes Modul davon abhängt. Das Paket
geht, Tabellen und Daten bleiben (endgültiges Löschen später über das Datenschutz-Center);
`migrate` legt den Migrationsstand beiseite und bei einer Neuinstallation zurück.
"""

import importlib
import shutil
import subprocess
import sys
from collections.abc import Callable
from importlib.metadata import entry_points

from .. import __version__
from .registry import ENTRY_POINT_GROUP, LoadedModule, discover, load_modules


class InstallError(Exception):
    """Installieren oder Entfernen nicht möglich (Meldung auf Deutsch)."""


def _pip(args: list[str]) -> None:
    """Paketverwaltung der laufenden Umgebung (uv, sonst pip)."""
    uv = shutil.which("uv")
    cmd = (
        [uv, "pip", *args, "--python", sys.executable]
        if uv
        else [sys.executable, "-m", "pip", *args]
    )
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise InstallError(f"Paketverwaltung meldet einen Fehler:\n{result.stderr.strip()}")


# In Tests ersetzbar
run_pip: Callable[[list[str]], None] = _pip


def loaded_modules(disabled: set[str] | None = None) -> list[LoadedModule]:
    importlib.invalidate_caches()
    return load_modules(discover(), core_version=__version__, disabled=disabled)


def distributions() -> dict[str, str]:
    """Modul-ID → Name des Python-Pakets, das es mitbringt."""
    result: dict[str, str] = {}
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        try:
            module_id = ep.load().manifest.id
        except Exception:  # noqa: BLE001
            continue
        if ep.dist is not None:
            result[module_id] = ep.dist.name
    return result


def install(spec: str, disabled: set[str] | None = None) -> list[LoadedModule]:
    """Paket installieren und prüfen; liefert die neu hinzugekommenen Module."""
    before = {m.key for m in loaded_modules(disabled)}
    run_pip(["install", spec])
    after = loaded_modules(disabled)
    new = [m for m in after if m.key not in before]
    if not new:
        raise InstallError(
            f"„{spec}“ enthält kein neues AuVo-Modul (Entry Point {ENTRY_POINT_GROUP}); "
            "ist es schon installiert?"
        )
    broken = [m for m in new if m.status != "active"]
    if broken:
        dists = distributions()
        names = sorted({dists[m.key] for m in new if m.key in dists})
        if names:
            run_pip(["uninstall", *names])
        reasons = "; ".join(f"{m.key}: {m.reason}" for m in broken)
        raise InstallError(f"Modul passt nicht und wurde wieder entfernt ({reasons})")
    return new


def check_uninstall(modules: list[LoadedModule], module_id: str, active_in: list[str]) -> str:
    """Prüft, ob ein Modul entfernt werden darf; liefert den Paketnamen."""
    from .tenant import dependents, name_of

    if not any(m.key == module_id for m in modules):
        raise InstallError(f"Modul „{module_id}“ ist nicht installiert")
    needed_by = [d for d in dependents(modules, module_id) if any(m.key == d for m in modules)]
    if needed_by:
        names = ", ".join(name_of(modules, d) for d in needed_by)
        raise InstallError(f"Diese Module brauchen „{module_id}“ und sind installiert: {names}")
    if active_in:
        raise InstallError(
            f"Modul „{name_of(modules, module_id)}“ ist noch aktiv in: {', '.join(active_in)}. "
            "Zuerst deaktivieren (System → Module oder "
            f"`auvo-erp modules deactivate {module_id} --tenant <kurzname>`)."
        )
    dist = distributions().get(module_id)
    if dist is None:
        raise InstallError(f"Paket des Moduls „{module_id}“ nicht gefunden")
    return dist


def uninstall(dist: str) -> None:
    run_pip(["uninstall", dist])
