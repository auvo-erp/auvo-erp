"""Audit-Log schreiben: ausdrückliche Ereignisse und automatische Änderungsprotokolle.

- `record()` für Anmeldung, Benutzer und Rechte (an der jeweiligen Stelle aufgerufen).
- Modelle, die mit `audited()` angemeldet sind, werden bei jedem Flush automatisch
  protokolliert (angelegt, geändert mit Alt/Neu je Feld, gelöscht), in derselben Transaktion.
  Wer und von wo steht in `session.info` (`set_actor`).
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, event, inspect, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from .models import AuditEntry

TECHNICAL = frozenset({"id", "tenant_id", "created_at", "updated_at"})


@dataclass(frozen=True)
class Actor:
    user_id: uuid.UUID | None
    label: str | None
    ip: str | None = None


CLI_ACTOR = Actor(None, "Kommandozeile")


def set_actor(session: AsyncSession, actor: Actor, tenant_id: uuid.UUID | None) -> None:
    """Wer ändert in dieser Sitzung (für die automatischen Einträge)."""
    session.info["audit_actor"] = actor
    session.info["audit_tenant"] = tenant_id


def _json(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, uuid.UUID | Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_json(v) for v in value]
    return str(value)


def record(
    session: AsyncSession | Session,
    *,
    tenant_id: uuid.UUID | None,
    category: str,
    action: str,
    summary: str,
    actor: Actor | None = None,
    entity_type: str | None = None,
    entity_id: Any = None,
    changes: dict | None = None,
) -> None:
    """Ereignis anfügen (ohne Commit, wird mit der laufenden Transaktion gespeichert)."""
    actor = actor or session.info.get("audit_actor") or Actor(None, None)
    session.add(
        AuditEntry(
            tenant_id=tenant_id,
            category=category,
            action=action,
            summary=summary,
            actor_id=actor.user_id,
            actor_label=actor.label,
            ip=actor.ip,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            changes=_json(changes) if changes else None,
        )
    )


# ---------- Automatische Protokolle für Fachdaten ----------


@dataclass(frozen=True)
class AuditSpec:
    action: str  # Präfix der Aktion, z. B. "party" → party.created
    noun: str  # für die Zusammenfassung, z. B. "Kunde"
    label: Callable[[Any], str]  # Bezeichnung des Datensatzes
    # Zu welchem Datensatz der Eintrag gehört (Verlauf), Standard: eigener
    entity: Callable[[Any], tuple[str, Any]] | None = None
    entity_type: str = ""
    labels: dict[str, str] = field(default_factory=dict)  # Spalte → deutsche Bezeichnung
    exclude: frozenset[str] = frozenset()
    category: str = "data"


_SPECS: dict[type, AuditSpec] = {}


def audited(model: type, spec: AuditSpec) -> None:
    """Modell für automatische Änderungsprotokolle anmelden (auch für Module)."""
    _SPECS[model] = spec


def _columns(obj: Any, spec: AuditSpec) -> list[str]:
    skip = TECHNICAL | spec.exclude
    return [a.key for a in inspect(obj).mapper.column_attrs if a.key not in skip]


def _field_changes(obj: Any, spec: AuditSpec) -> dict[str, list]:
    changes: dict[str, list] = {}
    state = inspect(obj)
    for key in _columns(obj, spec):
        hist = state.attrs[key].history
        if not hist.has_changes():
            continue
        old = hist.deleted[0] if hist.deleted else None
        new = hist.added[0] if hist.added else None
        if isinstance(old, dict) or isinstance(new, dict):
            # JSON-Felder (eigene Felder) je Schlüssel vergleichen
            old, new = old or {}, new or {}
            for k in sorted(set(old) | set(new)):
                if old.get(k) != new.get(k):
                    changes[f"{key}.{k}"] = [old.get(k), new.get(k)]
        elif old != new:
            changes[key] = [old, new]
    return changes


def _new_values(obj: Any, spec: AuditSpec) -> dict[str, list]:
    result: dict[str, list] = {}
    for key in _columns(obj, spec):
        value = getattr(obj, key)
        if value in (None, "", [], {}):
            continue
        if isinstance(value, dict):
            for k, v in value.items():
                result[f"{key}.{k}"] = [None, v]
        else:
            result[key] = [None, value]
    return result


def _names(changes: dict, spec: AuditSpec) -> str:
    def name(key: str) -> str:
        base, _, sub = key.partition(".")
        return sub if sub and base == "custom" else spec.labels.get(key, key)

    return ", ".join(dict.fromkeys(name(k) for k in changes))


def _entity(obj: Any, spec: AuditSpec) -> tuple[str, Any]:
    if spec.entity:
        return spec.entity(obj)
    return spec.entity_type or spec.action, obj.id


@event.listens_for(Session, "before_flush")
def _audit_flush(session: Session, _context, _instances) -> None:
    if not _SPECS or session.info.get("audit_off"):
        return
    tenant = session.info.get("audit_tenant") or session.info.get("tenant_id")
    # IDs vorab vergeben, damit Einträge auf neue Datensätze verweisen können
    for obj in session.new:
        if type(obj) in _SPECS and getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()
    entries: list[dict] = []
    for obj in list(session.new):
        spec = _SPECS.get(type(obj))
        if spec:
            entries.append(
                dict(
                    spec=spec,
                    obj=obj,
                    action=f"{spec.action}.created",
                    summary=f"{spec.noun} „{spec.label(obj)}“ angelegt",
                    changes=_new_values(obj, spec),
                )
            )
    for obj in list(session.dirty):
        spec = _SPECS.get(type(obj))
        if not spec or not session.is_modified(obj, include_collections=False):
            continue
        changes = _field_changes(obj, spec)
        if not changes:
            continue
        action, verb = f"{spec.action}.updated", "geändert"
        if set(changes) == {"archived_at"}:
            archived = changes["archived_at"][1] is not None
            action = f"{spec.action}.{'archived' if archived else 'restored'}"
            verb = "archiviert" if archived else "wiederhergestellt"
            changes = {}
        summary = f"{spec.noun} „{spec.label(obj)}“ {verb}"
        if changes:
            summary += f": {_names(changes, spec)}"
        entries.append(dict(spec=spec, obj=obj, action=action, summary=summary, changes=changes))
    for obj in list(session.deleted):
        spec = _SPECS.get(type(obj))
        if spec:
            entries.append(
                dict(
                    spec=spec,
                    obj=obj,
                    action=f"{spec.action}.deleted",
                    summary=f"{spec.noun} „{spec.label(obj)}“ gelöscht",
                    changes=None,
                )
            )
    for e in entries:
        entity_type, entity_id = _entity(e["obj"], e["spec"])
        record(
            session,
            tenant_id=tenant,
            category=e["spec"].category,
            action=e["action"],
            summary=e["summary"],
            entity_type=entity_type,
            entity_id=entity_id,
            changes=e["changes"],
        )


# ---------- Aufbewahrung ----------


async def purge(
    session: AsyncSession, *, login_months: int, change_years: int, today: datetime | None = None
) -> int:
    """Einträge nach Ablauf der Fristen löschen (alle Mandanten). Liefert die Anzahl."""
    t = today or datetime.now(UTC)
    login_limit = t - timedelta(days=round(login_months * 30.44))
    change_limit = t - timedelta(days=round(change_years * 365.25))
    await session.execute(text("SELECT set_config('auvo.audit_purge', 'on', true)"))
    result = await session.execute(
        delete(AuditEntry).where(
            ((AuditEntry.category == "login") & (AuditEntry.occurred_at < login_limit))
            | ((AuditEntry.category != "login") & (AuditEntry.occurred_at < change_limit))
        )
    )
    await session.execute(text("SELECT set_config('auvo.audit_purge', '', true)"))
    return result.rowcount or 0
