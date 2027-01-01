"""Migrationen von Kern und Modulen gemeinsam ausführen.

Der Kern hat seine Migrationen in `backend/alembic/versions` (Zweig "core"). Jedes Modul kann
einen eigenen Ordner mitbringen (`AuvoModule.migrations`). Seine erste Migration trägt den
Modul-Schlüssel als `branch_labels` und hängt per `depends_on` an der Kern-Migration, deren
Tabellen es braucht. `upgrade()` migriert alle Zweige (`heads`).

Immer `auvo-erp migrate` verwenden: Sobald ein Modul migriert ist, kennt `alembic` allein
dessen Revisionen nicht und bricht ab.
"""

import logging
import os
from collections.abc import Iterable
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, create_engine, pool, text

from .config import get_settings
from .modules.manifest import ModuleManifest
from .modules.registry import Candidate, discover
from .modules.replace import apply_replacements, replaced_modules

log = logging.getLogger(__name__)

# Installiert (Wheel) liegen die Kern-Migrationen im Paket (`_alembic`, siehe pyproject.toml),
# bei der Entwicklung (editierbare Installation) in backend/alembic.
_PACKAGED = Path(__file__).resolve().parent / "_alembic"
SCRIPT_LOCATION = (
    _PACKAGED if _PACKAGED.is_dir() else Path(__file__).resolve().parents[2] / "alembic"
)
CORE_VERSIONS = SCRIPT_LOCATION / "versions"


def module_migration_dirs(candidates: Iterable[Candidate] | None = None) -> dict[str, Path]:
    """Migrationsordner der installierten Module, Modul-ID → Ordner.

    Auch abgeschaltete Module werden migriert: ihre Tabellen bleiben bestehen, damit Daten
    beim Wiedereinschalten da sind. Module, die nicht laden, werden übersprungen.
    """
    dirs: dict[str, Path] = {}
    for name, loader in candidates if candidates is not None else discover():
        try:
            cls = loader()
            path = getattr(cls, "migrations", None)
            if path is None:
                continue
            path = Path(path)
            if not path.is_dir():
                raise FileNotFoundError(f"Migrationsordner fehlt: {path}")
            dirs[cls.manifest.id] = path
        except Exception:  # noqa: BLE001 – ein fehlerhaftes Modul stoppt den Kern nicht
            log.exception("Migrationen des Moduls %s nicht gefunden", name)
    return dirs


def alembic_config(
    candidates: Iterable[Candidate] | None = None,
    *,
    url: str | None = None,
    connection=None,
    dirs: dict[str, Path] | None = None,
) -> Config:
    """Alembic-Konfiguration für Kern und Module.

    url: statt `settings.owner_database_url`; connection: vorhandene Verbindung (Tests);
    dirs: Migrationsordner der Module (Standard: alle installierten).
    """
    cfg = Config()
    cfg.set_main_option("script_location", str(SCRIPT_LOCATION))
    cfg.set_main_option("path_separator", "os")
    if dirs is None:
        dirs = module_migration_dirs(candidates)
    locations = [CORE_VERSIONS, *dirs.values()]
    cfg.set_main_option("version_locations", os.pathsep.join(str(p) for p in locations))
    if url is not None:
        cfg.attributes["url"] = url
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def installed_manifests(candidates: Iterable[Candidate] | None = None) -> list[ModuleManifest]:
    """Manifeste der installierten Module, die sich laden lassen."""
    result: list[ModuleManifest] = []
    for name, loader in candidates if candidates is not None else discover():
        try:
            result.append(loader().manifest)
        except Exception:  # noqa: BLE001
            log.exception("Modul %s konnte nicht geladen werden", name)
    return result


def installed_modules(candidates: Iterable[Candidate] | None = None) -> dict[str, str]:
    """Installierte Module, die sich laden lassen: Modul-ID → Version. Ersetzte Module (seit
    0.36) zählen nicht, auch wenn ihr Paket noch installiert ist."""
    manifests = installed_manifests(candidates)
    replaced = replaced_modules(manifests)
    return {m.id: m.version for m in manifests if m.id not in replaced}


def _table_exists(conn: Connection, name: str) -> bool:
    return conn.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": name}).scalar_one()


def _park_removed(
    conn: Connection, installed: dict[str, str], replaced: dict[str, str] | None = None
) -> None:
    """Migrationsstand entfernter Module aus `alembic_version` nehmen (sonst bricht Alembic mit
    „Can't locate revision“ ab) und bei einer Neuinstallation zurücklegen. `replaced`: alte ID →
    ersetzendes Modul (nur für die Meldung)."""
    replaced = replaced or {}
    if not _table_exists(conn, "module_installs"):
        return
    rows = conn.execute(text("SELECT module_id, revisions, removed_at FROM module_installs")).all()
    for module_id, revisions, removed_at in rows:
        if module_id not in installed and removed_at is None:
            if revisions:
                conn.execute(
                    text("DELETE FROM alembic_version WHERE version_num = ANY(:r)"),
                    {"r": list(revisions)},
                )
            conn.execute(
                text("UPDATE module_installs SET removed_at = now() WHERE module_id = :m"),
                {"m": module_id},
            )
            if module_id in replaced:
                log.info("Modul %s ist durch %s ersetzt", module_id, replaced[module_id])
            else:
                log.warning("Modul %s ist nicht mehr installiert, seine Daten bleiben", module_id)
        elif module_id in installed and removed_at is not None:
            for rev in revisions:
                conn.execute(
                    text(
                        "INSERT INTO alembic_version (version_num) SELECT CAST(:r AS varchar) "
                        "WHERE NOT EXISTS (SELECT 1 FROM alembic_version "
                        "WHERE version_num = CAST(:r AS varchar))"
                    ),
                    {"r": rev},
                )


def _module_heads(cfg: Config, dirs: dict[str, Path], current: set[str]) -> dict[str, list[str]]:
    """Je Modul die Einträge in `alembic_version`, die zu seinem Migrationsordner gehören."""
    script = ScriptDirectory.from_config(cfg)
    owner = {d.resolve(): m for m, d in dirs.items()}
    result: dict[str, list[str]] = {m: [] for m in dirs}
    for rev in script.walk_revisions():
        module = owner.get(Path(rev.path).resolve().parent)
        if module is not None and rev.revision in current:
            result[module].append(rev.revision)
    return result


def sync_modules(
    conn: Connection,
    cfg: Config,
    installed: dict[str, str],
    dirs: dict[str, Path],
    *,
    seed_all: bool,
) -> None:
    """Nach dem Migrieren: installierte Module mit Version und Migrationsstand merken.

    seed_all: erstes Migrieren auf Kern 0.19 – die Module, die bisher liefen, werden in allen
    Mandanten aktiv. Später installierte Module sind in keinem Mandanten aktiv, bis die
    Verwaltung sie einschaltet.
    """
    current = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
    heads = _module_heads(cfg, dirs, current)
    for module_id, version in installed.items():
        conn.execute(
            text(
                "INSERT INTO module_installs (module_id, version, revisions) "
                "VALUES (:m, :v, :r) ON CONFLICT (module_id) DO UPDATE "
                "SET version = :v, revisions = :r, removed_at = NULL"
            ),
            {"m": module_id, "v": version, "r": heads.get(module_id, [])},
        )
    if not seed_all or not installed:
        return
    for tenant_id in conn.execute(text("SELECT id FROM tenants")).scalars().all():
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        for module_id in installed:
            conn.execute(
                text(
                    "INSERT INTO tenant_modules (module_id, active) VALUES (:m, true) "
                    "ON CONFLICT DO NOTHING"
                ),
                {"m": module_id},
            )
    conn.execute(text("SELECT set_config('app.tenant_id', '', true)"))
    log.warning("Module in allen Mandanten aktiviert (Umstellung auf Kern 0.19)")


def upgrade(candidates: Iterable[Candidate] | None = None, **kwargs) -> None:
    """Kern und alle Module auf den neuesten Stand bringen und die Modulliste pflegen."""
    candidates = list(candidates) if candidates is not None else discover()
    installed = installed_modules(candidates)
    # Migrationen ersetzter Module laufen nicht mehr; ihr Stand wird beiseitegelegt
    dirs = {k: v for k, v in module_migration_dirs(candidates).items() if k in installed}
    connection = kwargs.pop("connection", None)
    url = kwargs.pop("url", None)
    if connection is not None:
        _upgrade_on(connection, candidates, installed, dirs, **kwargs)
        return
    engine = create_engine(url or get_settings().owner_database_url, poolclass=pool.NullPool)
    try:
        with engine.begin() as conn:
            _upgrade_on(conn, candidates, installed, dirs, **kwargs)
    finally:
        engine.dispose()


def _upgrade_on(conn: Connection, candidates, installed, dirs, **kwargs) -> None:
    existing = _table_exists(conn, "alembic_version") and bool(
        conn.execute(text("SELECT count(*) FROM alembic_version")).scalar_one()
    )
    seed_all = existing and not _table_exists(conn, "tenant_modules")
    if existing:
        replaced = replaced_modules(m for m in installed_manifests(candidates) if m.id in installed)
        _park_removed(conn, installed, replaced)
    cfg = alembic_config(candidates, connection=conn, dirs=dirs, **kwargs)
    command.upgrade(cfg, "heads")
    if existing:
        manifests = [m for m in installed_manifests(candidates) if m.id in installed]
        apply_replacements(conn, manifests)
    sync_modules(conn, cfg, installed, dirs, seed_all=seed_all)
