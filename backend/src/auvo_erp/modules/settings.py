"""Einstellungen der Module je Mandant (`ctx.add_settings`, seit Kern 0.20).

Ein Modul beschreibt seine Einstellungen als Pydantic-Modell; jedes Feld braucht einen
Standardwert (auch `None`). Erlaubte Typen: `str`, `int`, `Decimal`, `bool`, `Literal[...]`
(Auswahl) und `SecretStr` (verschlüsselt gespeichert, nie wieder ausgegeben), jeweils auch mit
`| None`. Beschriftung und Hinweis aus `Field(title=…, description=…)`; ein mehrzeiliger Text
mit `Field(json_schema_extra={"multiline": True})`, Beschriftungen einer Auswahl mit
`json_schema_extra={"labels": {"wert": "Bezeichnung"}}`.

Der Kern speichert die Werte je Mandant (`module_settings`, JSONB), prüft sie mit dem Modell,
zeigt ein Formular unter System → Module und protokolliert Änderungen (Geheimnisse maskiert).
Lesen im Modul: `core_api.module_settings(session, settings, Modell)`.
"""

import types
import typing
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, SecretStr, ValidationError
from pydantic_core import PydanticUndefined
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..crypto import decrypt, encrypt
from .models import ModuleSetting

PURPOSE = "module-settings"
FieldType = Literal["text", "textarea", "integer", "decimal", "boolean", "select", "secret"]


@dataclass(frozen=True)
class SettingField:
    key: str
    label: str
    description: str
    type: FieldType
    nullable: bool
    default: Any
    options: tuple[tuple[str, str], ...] = ()
    # Geheimnis: Einstellungen, an die es geschickt wird (z. B. Server). Ändert sich eine, muss
    # es neu eingegeben werden, sonst ginge es an die neue Adresse.
    sent_to: tuple[str, ...] = ()


@dataclass(frozen=True)
class SettingsDef:
    module: str
    model: type[BaseModel]
    fields: tuple[SettingField, ...]
    # eigene Einstellungsseite des Moduls (Frontend-Pfad), zusätzlich zum Formular
    page: str | None = None


# Modul-ID → Einstellungen; beim Start der App neu gefüllt (`activate`)
SETTINGS: dict[str, SettingsDef] = {}


def _describe(module: str, key: str, info) -> SettingField:
    annotation = info.annotation
    nullable = False
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(args) != 1:
            raise ValueError(f"{module}: Einstellung {key} hat einen nicht unterstützten Typ")
        nullable = True
        annotation = args[0]
    if info.default is PydanticUndefined and info.default_factory is None:
        raise ValueError(f"{module}: Einstellung {key} braucht einen Standardwert (auch None)")
    extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
    options: tuple[tuple[str, str], ...] = ()
    if typing.get_origin(annotation) is Literal:
        labels = extra.get("labels") or {}
        options = tuple((str(v), str(labels.get(v, v))) for v in typing.get_args(annotation))
        kind: FieldType = "select"
    elif annotation is SecretStr:
        kind = "secret"
    elif annotation is bool:
        kind = "boolean"
    elif annotation is int:
        kind = "integer"
    elif annotation is Decimal:
        kind = "decimal"
    elif annotation is str:
        kind = "textarea" if extra.get("multiline") else "text"
    else:
        raise ValueError(f"{module}: Einstellung {key} hat einen nicht unterstützten Typ")
    default = None if kind == "secret" else info.get_default(call_default_factory=True)
    if isinstance(default, Decimal):
        default = str(default)
    return SettingField(
        key=key,
        label=info.title or key,
        description=info.description or "",
        type=kind,
        nullable=nullable,
        default=default,
        options=options,
        sent_to=tuple(extra.get("sent_to") or ()) if kind == "secret" else (),
    )


def register_settings(module: str, model: type[BaseModel], page: str | None = None) -> None:
    if module in SETTINGS:
        raise ValueError(f"{module}: Einstellungen sind schon angemeldet")
    fields = tuple(_describe(module, k, info) for k, info in model.model_fields.items())
    for f in fields:
        if missing := set(f.sent_to) - model.model_fields.keys():
            raise ValueError(f"{module}: sent_to von {f.key} kennt {', '.join(missing)} nicht")
    SETTINGS[module] = SettingsDef(module=module, model=model, fields=fields, page=page)


def definition_for(model: type[BaseModel]) -> SettingsDef:
    for d in SETTINGS.values():
        if d.model is model:
            return d
    raise LookupError(f"Einstellungen {model.__name__} sind nicht angemeldet (ctx.add_settings)")


# ---------- Speichern und Lesen ----------


async def _row(session: AsyncSession, module: str) -> ModuleSetting | None:
    return await session.scalar(select(ModuleSetting).where(ModuleSetting.module_id == module))


def _plain(d: SettingsDef, stored: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """Gespeicherte Werte mit entschlüsselten Geheimnissen (nur zum Prüfen und Lesen)."""
    secret = {f.key for f in d.fields if f.type == "secret"}
    result: dict[str, Any] = {}
    for key, value in stored.items():
        if key in secret and value is not None:
            value = decrypt(
                settings,
                PURPOSE,
                value,
                "Einstellung nicht lesbar: AUVO_SECRET_KEY wurde geändert, bitte neu eintragen",
            )
        result[key] = value
    return result


def _validate(d: SettingsDef, values: dict[str, Any]) -> BaseModel:
    known = {f.key for f in d.fields}
    return d.model.model_validate({k: v for k, v in values.items() if k in known})


async def load(session: AsyncSession, settings: Settings, d: SettingsDef) -> BaseModel:
    """Einstellungen des Mandanten als Modell; ungültig gewordene Werte (nach einem Update des
    Moduls) fallen auf den Standard zurück."""
    row = await _row(session, d.module)
    values = _plain(d, dict(row.values) if row else {}, settings)
    while True:
        try:
            return _validate(d, values)
        except ValidationError as exc:
            if not values:
                raise
            if any(not e.get("loc") for e in exc.errors()):
                return _validate(d, {})  # Prüfung über mehrere Felder: alles auf Standard
            bad = {e["loc"][0] for e in exc.errors()}
            if not bad & values.keys():
                raise
            values = {k: v for k, v in values.items() if k not in bad}


async def public_values(session: AsyncSession, d: SettingsDef) -> tuple[dict[str, Any], list[str]]:
    """Werte für das Formular: Geheimnisse nie im Klartext, nur ob sie gesetzt sind."""
    row = await _row(session, d.module)
    stored = dict(row.values) if row else {}
    values: dict[str, Any] = {}
    secrets_set: list[str] = []
    for f in d.fields:
        if f.type == "secret":
            values[f.key] = None
            if stored.get(f.key) is not None:
                secrets_set.append(f.key)
        else:
            values[f.key] = stored.get(f.key, f.default)
    return values, secrets_set


_MESSAGES = {
    "int_parsing": "keine ganze Zahl",
    "int_from_float": "keine ganze Zahl",
    "decimal_parsing": "keine Zahl",
    "bool_parsing": "Ja oder Nein erwartet",
    "bool_type": "Ja oder Nein erwartet",
    "string_type": "Text erwartet",
    "missing": "fehlt",
}


def _german(e: dict[str, Any], d: SettingsDef) -> str:
    kind = e.get("type", "")
    ctx = e.get("ctx") or {}
    if kind in _MESSAGES:
        return _MESSAGES[kind]
    if kind == "literal_error" and e.get("loc"):
        field = next((f for f in d.fields if f.key == e["loc"][0]), None)
        allowed = ", ".join(label for _, label in field.options) if field else ""
        return f"unbekannter Wert (erlaubt: {allowed})"
    if kind == "string_too_long":
        return f"zu lang (höchstens {ctx.get('max_length', '?')} Zeichen)"
    if kind == "string_too_short":
        return "darf nicht leer sein"
    if kind.startswith(("greater", "less")):
        limit = next(iter(ctx.values()), "")
        word = {
            "greater_than": "größer als",
            "greater_than_equal": "mindestens",
            "less_than": "kleiner als",
            "less_than_equal": "höchstens",
        }.get(kind, "")
        return f"muss {word} {limit} sein".replace("  ", " ")
    if kind == "none_required" or kind.endswith("_type"):
        return "darf nicht leer sein"
    if kind in ("value_error", "assertion_error"):
        return str(ctx.get("error") or e.get("msg", "ungültig")).removeprefix("Value error, ")
    return "ungültige Angabe"


def _show(f: SettingField, value: Any) -> Any:
    if f.type == "secret":
        return "gesetzt" if value is not None else "nicht gesetzt"
    if f.type == "select":
        return dict(f.options).get(str(value), value) if value is not None else None
    return value


async def save(
    session: AsyncSession,
    settings: Settings,
    d: SettingsDef,
    changes: dict[str, Any],
    *,
    name: str,
    user_id: uuid.UUID | None = None,
) -> None:
    """Geänderte Werte prüfen und speichern (ohne Commit). `None` oder "" setzt einen Wert auf
    den Standard zurück (Geheimnisse: entfernen); fehlende Schlüssel bleiben unverändert.
    Fehler als 422 an `values.<schlüssel>`."""
    from ..audit.service import record
    from ..fields.validation import raise_errors

    fields = {f.key: f for f in d.fields}
    unknown = [k for k in changes if k not in fields]
    raise_errors([(("body", "values", k), "unbekannte Einstellung") for k in unknown])
    row = await _row(session, d.module)
    stored = dict(row.values) if row else {}
    plain = _plain(d, stored, settings)
    merged = dict(plain)
    for key, value in changes.items():
        if value is None or value == "":
            merged.pop(key, None)
        else:
            merged[key] = value
    try:
        model = _validate(d, merged)
    except ValidationError as exc:
        # Fehler ohne Feld (Prüfung über mehrere Felder im Modell) gelten dem ganzen Formular
        raise_errors([(("body", "values", *e["loc"]), _german(e, d)) for e in exc.errors()])
        raise
    dumped = model.model_dump(mode="json")
    new: dict[str, Any] = {}
    for key, f in fields.items():
        if key not in merged:
            continue
        if f.type == "secret":
            raw = getattr(model, key)
            value = raw.get_secret_value() if isinstance(raw, SecretStr) else raw
            new[key] = (
                stored[key]
                if key not in changes and key in stored
                else encrypt(settings, PURPOSE, value)
                if value is not None
                else None
            )
        else:
            new[key] = dumped[key]

    raise_errors(
        [
            (("body", "values", key), "Server geändert: Bitte neu eingeben")
            for key, f in fields.items()
            if stored.get(key) is not None
            and key not in changes
            and any(
                new.get(t) is not None and new[t] != stored.get(t, fields[t].default)
                for t in f.sent_to
            )
        ]
    )

    diff = {}
    for key, f in fields.items():
        before = stored.get(key) if f.type == "secret" else stored.get(key, f.default)
        after = new.get(key) if f.type == "secret" else new.get(key, f.default)
        if f.type == "secret":
            changed = key in changes and (before is not None or after is not None)
        else:
            changed = before != after
        if changed:
            diff[f.label] = [_show(f, before), _show(f, after)]
    if not diff:
        return
    await session.execute(
        insert(ModuleSetting)
        .values(module_id=d.module, values=new, updated_by=user_id)
        .on_conflict_do_update(
            index_elements=["tenant_id", "module_id"],
            set_={"values": new, "updated_by": user_id, "updated_at": _now()},
        )
    )
    record(
        session,
        tenant_id=session.info.get("tenant_id"),
        category="data",
        action="module.settings_changed",
        summary=f"Einstellungen von „{name}“ geändert",
        entity_type="module",
        entity_id=d.module,
        changes=diff,
    )


def _now():
    from sqlalchemy import text

    return text("now()")
