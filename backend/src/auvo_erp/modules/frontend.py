"""Frontend-Teile der Module in das Kern-Frontend einspielen (`auvo-erp modules frontend`).

Ein Modul gibt mit `AuvoModule.frontend` einen Ordner an, der eine `index.tsx` mit
`export const routes: ModuleRoute[]` enthält. Er wird nach `frontend/src/modules/<id>/`
kopiert; danach baut Vite ihn mit ein (im Entwicklungsbetrieb sofort, sonst `npm run build`).
"""

import logging
import shutil
from collections.abc import Iterable
from pathlib import Path

from .registry import Candidate, discover

log = logging.getLogger(__name__)

# Bei der Entwicklung: backend/src/auvo_erp/modules → <repo>/frontend/src/modules
DEFAULT_TARGET = Path(__file__).resolve().parents[4] / "frontend" / "src" / "modules"
_IGNORE = shutil.ignore_patterns("__pycache__", "node_modules", "*.pyc")


def module_frontends(candidates: Iterable[Candidate] | None = None) -> dict[str, Path]:
    """Frontend-Ordner der installierten Module, Modul-ID → Ordner (mit index.tsx)."""
    found: dict[str, Path] = {}
    for name, loader in candidates if candidates is not None else discover():
        try:
            cls = loader()
            path = getattr(cls, "frontend", None)
            if path is None:
                continue
            path = Path(path)
            if not (path / "index.tsx").is_file():
                raise FileNotFoundError(f"{path}/index.tsx fehlt")
            found[cls.manifest.id] = path
        except Exception:  # noqa: BLE001 – ein fehlerhaftes Modul stoppt den Kern nicht
            log.exception("Frontend des Moduls %s nicht gefunden", name)
    return found


def sync_frontends(
    target: Path = DEFAULT_TARGET, candidates: Iterable[Candidate] | None = None
) -> dict[str, Path]:
    """Ordner der Module nach target/<id> kopieren, alte Modulordner entfernen."""
    if not target.is_dir():
        raise FileNotFoundError(f"Zielordner fehlt: {target}")
    found = module_frontends(candidates)
    for old in target.iterdir():
        if old.is_dir() and old.name not in found:
            shutil.rmtree(old)
    for module_id, source in found.items():
        dest = target / module_id
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(source, dest, ignore=_IGNORE)
    return found
