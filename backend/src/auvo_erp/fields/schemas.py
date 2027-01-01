"""API-Schemas und fachliche Prüfung der Felddefinitionen."""

import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import KEY_PATTERN, FieldDefinition
from .validation import NUMBER_TYPES, OPTION_TYPES, SEARCHABLE_TYPES, convert

# Objekte, die eigene Felder haben können. Module melden ihre Objekte über
# `ModuleContext.add_field_entity()` an (Schlüssel `<modul>.<name>`).
ENTITIES: dict[str, str] = {
    "party": "Kunden und Lieferanten",
    "contact": "Ansprechpartner",
}


def register_entity(key: str, label: str) -> None:
    existing = ENTITIES.get(key)
    if existing is not None and existing != label:
        raise ValueError(f"Objekt {key} ist schon als „{existing}“ angemeldet")
    ENTITIES[key] = label


FieldType = Literal[
    "text",
    "textarea",
    "integer",
    "decimal",
    "currency",
    "percent",
    "date",
    "datetime",
    "boolean",
    "select",
    "multiselect",
    "email",
    "phone",
    "url",
]
Sensitivity = Literal["normal", "sensitive"]
LegalBasis = Literal[
    "consent",
    "contract",
    "legal_obligation",
    "vital_interests",
    "public_task",
    "legitimate_interests",
]

# Welche Regeln in `config` zu welchem Feldtyp passen
CONFIG_KEYS: dict[str, set[str]] = {
    "text": {"max_length", "pattern", "pattern_hint"},
    "textarea": {"max_length"},
    "integer": {"min", "max"},
    "decimal": {"min", "max", "decimals"},
    "currency": {"min", "max", "decimals"},
    "percent": {"min", "max", "decimals"},
    "select": {"options"},
    "multiselect": {"options"},
}
MAX_LENGTH_LIMIT = {"text": 1000, "textarea": 20000}


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class FieldOption(_Base):
    key: str = Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9_\-]+$")
    label: str = Field(min_length=1, max_length=100)
    archived: bool = False


class FieldConfig(_Base):
    max_length: int | None = Field(None, ge=1, le=10_000)
    pattern: str | None = Field(None, max_length=200)
    pattern_hint: str | None = Field(None, max_length=200)
    min: Decimal | None = None
    max: Decimal | None = None
    decimals: int | None = Field(None, ge=0, le=6)
    options: list[FieldOption] | None = None

    @model_validator(mode="before")
    @classmethod
    def _known_keys(cls, data: Any) -> Any:
        if isinstance(data, dict):
            unknown = set(data) - set(cls.model_fields)
            if unknown:
                raise ValueError(f"Unbekannte Regel: {', '.join(sorted(unknown))}")
        return data


class _DefinitionFields(_Base):
    label: str = Field(min_length=1, max_length=100)
    help_text: str | None = None
    required: bool = False
    default_value: Any = None
    config: FieldConfig = Field(default_factory=FieldConfig)
    group_name: str | None = Field(None, max_length=100)
    position: int = Field(0, ge=-10000, le=10000)
    searchable: bool = False
    is_personal: bool = False
    sensitivity: Sensitivity = "normal"
    special_category: bool = False
    purpose: str | None = None
    legal_basis: LegalBasis | None = None
    retention_rule: str | None = None


class FieldDefinitionCreate(_DefinitionFields):
    entity: str = Field(min_length=1, max_length=50)
    key: str = Field(min_length=1, max_length=50, pattern=KEY_PATTERN)
    field_type: FieldType


class FieldDefinitionPatch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    # Nur zur Fehlermeldung: diese drei sind nach dem Anlegen unveränderlich
    entity: str | None = None
    key: str | None = None
    field_type: str | None = None

    label: str | None = Field(None, min_length=1, max_length=100)
    help_text: str | None = None
    required: bool | None = None
    default_value: Any = None
    config: FieldConfig | None = None
    group_name: str | None = Field(None, max_length=100)
    position: int | None = Field(None, ge=-10000, le=10000)
    searchable: bool | None = None
    is_personal: bool | None = None
    sensitivity: Sensitivity | None = None
    special_category: bool | None = None
    purpose: str | None = None
    legal_basis: LegalBasis | None = None
    retention_rule: str | None = None
    archived: bool | None = None


class FieldDefinitionOut(_Base):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    entity: str
    key: str
    label: str
    help_text: str | None
    field_type: FieldType
    required: bool
    default_value: Any
    config: dict
    group_name: str | None
    position: int
    searchable: bool
    is_personal: bool
    sensitivity: Sensitivity
    special_category: bool
    purpose: str | None
    legal_basis: LegalBasis | None
    retention_rule: str | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class EntityOut(_Base):
    key: str
    label: str


# ---------- Fachliche Prüfung ----------


def check_definition(
    data: FieldDefinitionCreate, existing: FieldDefinition | None = None
) -> tuple[list[tuple[tuple, str]], dict[str, Any]]:
    """Prüft eine vollständige Definition. Liefert Fehler (Pfad, Text) und die Spaltenwerte."""
    errors: list[tuple[tuple, str]] = []
    t = data.field_type
    config = data.config.model_dump(mode="json", exclude_none=True)

    if data.entity not in ENTITIES:
        errors.append((("entity",), "Unbekanntes Objekt"))

    # Datenschutz
    if data.special_category:
        errors.append(
            (
                ("special_category",),
                "Felder für besondere Kategorien personenbezogener Daten "
                "(Art. 9 DSGVO, z. B. Gesundheitsdaten) sind gesperrt",
            )
        )
    if data.is_personal:
        for name in ("purpose", "legal_basis", "retention_rule"):
            if not getattr(data, name):
                errors.append(((name,), "Pflicht bei personenbezogenen Feldern"))

    # Regeln je Feldtyp
    allowed = CONFIG_KEYS.get(t, set())
    for name in config:
        if name not in allowed:
            errors.append((("config", name), "Passt nicht zum Feldtyp"))
    if (
        "max_length" in config
        and t in MAX_LENGTH_LIMIT
        and config["max_length"] > MAX_LENGTH_LIMIT[t]
    ):
        errors.append((("config", "max_length"), f"Höchstens {MAX_LENGTH_LIMIT[t]}"))
    if "pattern" in config:
        try:
            re.compile(config["pattern"])
        except re.error:
            errors.append((("config", "pattern"), "Kein gültiger regulärer Ausdruck"))
    if t in NUMBER_TYPES and data.config.min is not None and data.config.max is not None:
        if data.config.min > data.config.max:
            errors.append((("config", "max"), "Maximum ist kleiner als Minimum"))
    if t in OPTION_TYPES:
        options = config.get("options") or []
        keys = [o["key"] for o in options]
        if not options:
            errors.append((("config", "options"), "Mindestens eine Option angeben"))
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        if dupes:
            errors.append((("config", "options"), f"Optionsschlüssel doppelt: {', '.join(dupes)}"))
        if existing is not None:
            removed = [o["key"] for o in existing.config.get("options", []) if o["key"] not in keys]
            if removed:
                errors.append(
                    (
                        ("config", "options"),
                        "Optionen lassen sich nicht entfernen, nur archivieren: "
                        + ", ".join(removed),
                    )
                )

    if data.searchable and t not in SEARCHABLE_TYPES:
        errors.append(
            (("searchable",), "Nur Text-, E-Mail-, Telefon- und URL-Felder sind durchsuchbar")
        )

    # Standardwert wie einen normalen Wert prüfen
    default = None
    if not errors and data.default_value is not None:
        probe = FieldDefinition(field_type=t, config=config)
        try:
            default = convert(probe, data.default_value)
        except ValueError as exc:
            errors.append((("default_value",), str(exc)))

    values = data.model_dump(exclude={"config", "default_value"})
    values.update(config=config, default_value=default)
    return errors, values
