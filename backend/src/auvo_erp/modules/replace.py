"""Modul ersetzt Modul (seit 0.36): beim Zusammenlegen einmalig übernehmen, was der Kern über
das alte Modul weiß.

Ein Modul gibt im Manifest `replaces=["alt"]` an. `auvo-erp migrate` legt dann den
Migrationsstand des alten Moduls beiseite (wie bei einem entfernten Modul), führt die
Migrationen aus (das neue Modul benennt dabei die Tabellen des alten um,
`migration_utils.adopt_table`) und zieht danach je Mandant um:

- Freischaltung: aktiv, wenn das alte oder das neue Modul aktiv war
- Einstellungen: Werte des alten Moduls (Geheimnisse verschlüsselt, unverändert), umbenannt
  nach `replace_settings`; bei gleichem Schlüssel gilt das neue Modul
- Rechte in Rollen: "<alt>.<x>" → "<präfix>.<x>" (`replace_permissions`, Standard
  "<neu>.<alt>"), auch Muster wie "<alt>.*"
- Aufgaben, Nummernkreise (mit Zählerstand), Belegarten mit Vorlagen, Objekte eigener Felder,
  Widgets: "<alt>.<x>" → `replace_keys` bzw. "<neu>.<x>"
- Favoriten: Pfade nach `replace_paths`

und schreibt einen Eintrag ins Audit-Log. `module_installs.replaced_by` merkt sich den Umzug;
ein zweiter Lauf tut nichts. Alles läuft in der Transaktion von `auvo-erp migrate`: Geht ein
Schritt schief (z. B. ein Nummernkreis gibt es im neuen Modul schon), bleibt alles beim Alten.
"""

import json
import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import Connection, text

from .manifest import ModuleManifest

log = logging.getLogger(__name__)


class ReplaceError(RuntimeError):
    """Umzug nicht möglich (z. B. Schlüssel im neuen Modul schon vergeben)."""


def replaced_modules(manifests: Iterable[ModuleManifest]) -> dict[str, str]:
    """Ersetzte Module: alte ID → ID des ersetzenden Moduls."""
    result: dict[str, str] = {}
    for m in manifests:
        for old in m.replaces:
            if old in result:
                raise ReplaceError(f"Modul {old} wird von {result[old]} und {m.id} ersetzt")
            result[old] = m.id
    return result


@dataclass
class _Report:
    """Was je Mandant umgezogen ist (für das Audit-Log, ohne Werte von Einstellungen)."""

    active: bool | None = None
    settings: list[str] = field(default_factory=list)
    settings_dropped: list[str] = field(default_factory=list)
    permissions: dict[str, str] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)
    widgets: int = 0
    favorites: int = 0

    def changes(self) -> dict:
        data = {
            "active": self.active,
            "settings": self.settings,
            "settings_dropped": self.settings_dropped,
            "permissions": self.permissions,
            "keys": self.keys,
            "widgets": self.widgets,
            "favorites": self.favorites,
        }
        return {k: v for k, v in data.items() if v not in (None, [], {}, 0)}


def _new_key(manifest: ModuleManifest, old_id: str, key: str) -> str:
    return manifest.replace_keys.get(key, f"{manifest.id}.{key.split('.', 1)[1]}")


def _permission(manifest: ModuleManifest, old_id: str, permission: str) -> str:
    prefix = manifest.replace_permissions.get(old_id, f"{manifest.id}.{old_id}")
    return f"{prefix}.{permission.split('.', 1)[1]}"


def _rename_keys(
    conn: Connection,
    manifest: ModuleManifest,
    old_id: str,
    report: _Report,
    *,
    table: str,
    column: str,
    label: str,
    unique: bool,
) -> None:
    """Schlüssel "<alt>.<x>" in einer Spalte umbenennen; vergebene Ziele sind ein Fehler."""
    rows = conn.execute(
        text(f"SELECT DISTINCT {column} FROM {table} WHERE {column} LIKE :p"),
        {"p": f"{old_id}.%"},
    ).scalars()
    for key in list(rows):
        new = _new_key(manifest, old_id, key)
        if unique:
            taken = conn.execute(
                text(f"SELECT 1 FROM {table} WHERE {column} = :n LIMIT 1"), {"n": new}
            ).first()
            if taken:
                raise ReplaceError(
                    f"{label} {new} gibt es schon; {key} kann nicht übernommen werden "
                    f"(replace_keys im Manifest von {manifest.id} anpassen)"
                )
        conn.execute(
            text(f"UPDATE {table} SET {column} = :n WHERE {column} = :o"), {"n": new, "o": key}
        )
        report.keys[key] = new


def _move_tenant(conn: Connection, manifest: ModuleManifest, old_id: str) -> _Report:
    report = _Report()
    new_id = manifest.id

    # Freischaltung
    old_active = conn.execute(
        text("SELECT active FROM tenant_modules WHERE module_id = :m"), {"m": old_id}
    ).scalar_one_or_none()
    if old_active is not None:
        conn.execute(
            text(
                "INSERT INTO tenant_modules (module_id, active) VALUES (:m, :a) "
                "ON CONFLICT (tenant_id, module_id) DO UPDATE "
                "SET active = tenant_modules.active OR EXCLUDED.active, changed_at = now()"
            ),
            {"m": new_id, "a": old_active},
        )
        conn.execute(text("DELETE FROM tenant_modules WHERE module_id = :m"), {"m": old_id})
        report.active = old_active

    # Einstellungen
    old_values = conn.execute(
        text('SELECT "values" FROM module_settings WHERE module_id = :m'), {"m": old_id}
    ).scalar_one_or_none()
    if old_values is not None:
        new_values = (
            conn.execute(
                text('SELECT "values" FROM module_settings WHERE module_id = :m'), {"m": new_id}
            ).scalar_one_or_none()
            or {}
        )
        merged = dict(new_values)
        for key, value in old_values.items():
            target = manifest.replace_settings.get(f"{old_id}.{key}", key)
            if target in new_values:
                report.settings_dropped.append(key)
            else:
                merged[target] = value
                report.settings.append(key if target == key else f"{key} → {target}")
        conn.execute(
            text(
                'INSERT INTO module_settings (module_id, "values") VALUES (:m, CAST(:v AS jsonb)) '
                "ON CONFLICT (tenant_id, module_id) DO UPDATE "
                'SET "values" = EXCLUDED."values", updated_at = now()'
            ),
            {"m": new_id, "v": json.dumps(merged)},
        )
        conn.execute(text("DELETE FROM module_settings WHERE module_id = :m"), {"m": old_id})

    # Rechte in Rollen (auch Muster wie "<alt>.*")
    rows = conn.execute(
        text("SELECT role_id, permission FROM role_permissions WHERE permission LIKE :p"),
        {"p": f"{old_id}.%"},
    ).all()
    for role_id, permission in rows:
        new = _permission(manifest, old_id, permission)
        conn.execute(
            text(
                "INSERT INTO role_permissions (role_id, permission) VALUES (:r, :n) "
                "ON CONFLICT DO NOTHING"
            ),
            {"r": role_id, "n": new},
        )
        conn.execute(
            text("DELETE FROM role_permissions WHERE role_id = :r AND permission = :o"),
            {"r": role_id, "o": permission},
        )
        report.permissions[permission] = new

    # Schlüssel in Kern-Tabellen
    _rename_keys(
        conn, manifest, old_id, report,
        table="number_ranges", column="key", label="Nummernkreis", unique=True,
    )  # fmt: skip
    _rename_keys(
        conn, manifest, old_id, report,
        table="field_definitions", column="entity", label="Objekt für eigene Felder", unique=True,
    )  # fmt: skip
    _rename_keys(
        conn, manifest, old_id, report,
        table="document_templates", column="kind", label="Belegart", unique=True,
    )  # fmt: skip
    # Aufgaben: letzter Lauf zählt, ein schon vorhandener Eintrag des neuen Moduls bleibt
    for key in list(
        conn.execute(
            text("SELECT job_key FROM module_jobs WHERE job_key LIKE :p"), {"p": f"{old_id}.%"}
        ).scalars()
    ):
        new = _new_key(manifest, old_id, key)
        if conn.execute(text("SELECT 1 FROM module_jobs WHERE job_key = :n"), {"n": new}).first():
            conn.execute(text("DELETE FROM module_jobs WHERE job_key = :o"), {"o": key})
        else:
            conn.execute(
                text("UPDATE module_jobs SET job_key = :n WHERE job_key = :o"), {"n": new, "o": key}
            )
        report.keys[key] = new

    # Widgets in Dashboards und Vorlagen
    for dash_id, items in conn.execute(text("SELECT id, items FROM dashboards")).all():
        changed = 0
        for item in items:
            widget = item.get("widget", "")
            if isinstance(widget, str) and widget.startswith(f"{old_id}."):
                item["widget"] = _new_key(manifest, old_id, widget)
                changed += 1
        if changed:
            conn.execute(
                text("UPDATE dashboards SET items = CAST(:i AS jsonb) WHERE id = :d"),
                {"i": json.dumps(items), "d": dash_id},
            )
            report.widgets += changed

    # Favoriten
    if manifest.replace_paths:
        rows = conn.execute(
            text("SELECT user_id, value FROM user_preferences WHERE key = 'nav.favorites'")
        ).all()
        for user_id, value in rows:
            paths = list(value or [])
            changed = 0
            for i, path in enumerate(paths):
                for old, new in manifest.replace_paths.items():
                    if path == old or path.startswith(f"{old}/"):
                        paths[i] = new + path[len(old) :]
                        changed += 1
                        break
            if changed:
                # doppelte Einträge nach dem Umschreiben entfernen
                unique = list(dict.fromkeys(paths))
                conn.execute(
                    text(
                        "UPDATE user_preferences SET value = CAST(:v AS jsonb) "
                        "WHERE user_id = :u AND key = 'nav.favorites'"
                    ),
                    {"v": json.dumps(unique), "u": user_id},
                )
                report.favorites += changed
    return report


def apply_replacements(conn: Connection, manifests: Iterable[ModuleManifest]) -> list[str]:
    """Ausstehende Umzüge ausführen (nach den Migrationen). Gibt die erledigten zurück."""
    done: list[str] = []
    for manifest in manifests:
        for old_id in manifest.replaces:
            row = conn.execute(
                text("SELECT replaced_by FROM module_installs WHERE module_id = :m"),
                {"m": old_id},
            ).first()
            if row is None or row.replaced_by is not None:
                continue  # nie installiert oder schon umgezogen
            for tenant_id in conn.execute(text("SELECT id FROM tenants")).scalars().all():
                conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)}
                )
                report = _move_tenant(conn, manifest, old_id)
                conn.execute(
                    text(
                        "INSERT INTO audit_log (id, tenant_id, occurred_at, category, action, "
                        "actor_label, entity_type, entity_id, summary, changes) "
                        "VALUES (:id, :t, :at, 'access', 'module.replace', 'auvo-erp migrate', "
                        "'module', :e, :s, CAST(:c AS jsonb))"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "t": tenant_id,
                        "at": datetime.now(UTC),
                        "e": manifest.id,
                        "s": f"Modul {old_id} durch {manifest.id} ersetzt",
                        "c": json.dumps(report.changes()),
                    },
                )
            conn.execute(text("SELECT set_config('app.tenant_id', '', true)"))
            conn.execute(
                text(
                    "UPDATE module_installs SET replaced_by = :n, "
                    "removed_at = coalesce(removed_at, now()) WHERE module_id = :m"
                ),
                {"n": manifest.id, "m": old_id},
            )
            log.warning("Modul %s durch %s ersetzt", old_id, manifest.id)
            done.append(old_id)
    return done
