"""Datenmodell Eigene Felder: Felddefinitionen.

Die Werte selbst stehen in der JSONB-Spalte `custom` des jeweiligen Objekts
(z. B. `parties.custom`), die Definitionen beschreiben Schlüssel, Typ, Prüfregeln,
Layout und Datenschutz-Angaben.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..tenants.models import TenantScoped

FIELD_TYPES = (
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
)
SENSITIVITIES = ("normal", "sensitive")
# Art. 6 Abs. 1 DSGVO, lit. a–f
LEGAL_BASES = (
    "consent",
    "contract",
    "legal_obligation",
    "vital_interests",
    "public_task",
    "legitimate_interests",
)
KEY_PATTERN = r"^[a-z][a-z0-9_]*$"


class FieldDefinition(TenantScoped, Base):
    __tablename__ = "field_definitions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "entity", "key", name="uq_field_definitions_tenant_entity_key"
        ),
        CheckConstraint(f"key ~ '{KEY_PATTERN}'", name="ck_field_definitions_key"),
        CheckConstraint(f"field_type IN {FIELD_TYPES}", name="ck_field_definitions_field_type"),
        CheckConstraint(f"sensitivity IN {SENSITIVITIES}", name="ck_field_definitions_sensitivity"),
        CheckConstraint(
            f"legal_basis IS NULL OR legal_basis IN {LEGAL_BASES}",
            name="ck_field_definitions_legal_basis",
        ),
        # Personenbezogene Felder brauchen Zweck, Rechtsgrundlage und Löschregel
        CheckConstraint(
            "NOT is_personal OR (purpose IS NOT NULL AND legal_basis IS NOT NULL"
            " AND retention_rule IS NOT NULL)",
            name="ck_field_definitions_privacy",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Objekt, zu dem das Feld gehört, z. B. "party" oder "contact"
    entity: Mapped[str] = mapped_column(String(50), nullable=False)
    # Technischer Schlüssel in `custom`, nach dem Anlegen unveränderlich
    key: Mapped[str] = mapped_column(String(50), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    help_text: Mapped[str | None] = mapped_column(Text)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False)

    required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    default_value: Mapped[object | None] = mapped_column(JSONB)
    # Typabhängige Regeln: max_length, pattern, min, max, decimals, options
    config: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)

    group_name: Mapped[str | None] = mapped_column(String(100))
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    searchable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)

    # Datenschutz
    is_personal: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    sensitivity: Mapped[str] = mapped_column(
        String(20), server_default=text("'normal'"), nullable=False
    )
    # Besondere Kategorien nach Art. 9 DSGVO – derzeit von der API immer abgelehnt
    special_category: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    purpose: Mapped[str | None] = mapped_column(Text)
    legal_basis: Mapped[str | None] = mapped_column(String(30))
    # Vorerst Freitext; wird zum Verweis auf eine Frist, sobald das Löschkonzept steht
    retention_rule: Mapped[str | None] = mapped_column(Text)

    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def _register_audit() -> None:
    from ..audit.service import AuditSpec, audited

    audited(
        FieldDefinition,
        AuditSpec(
            action="field",
            noun="Eigenes Feld",
            label=lambda f: f.label,
            entity_type="field",
            labels={
                "label": "Bezeichnung",
                "help_text": "Hilfetext",
                "required": "Pflichtfeld",
                "default_value": "Standardwert",
                "config": "Einstellungen",
                "group_name": "Gruppe",
                "position": "Reihenfolge",
                "searchable": "Durchsuchbar",
                "purpose": "Zweck",
                "legal_basis": "Rechtsgrundlage",
                "retention_rule": "Löschregel",
                "archived_at": "Archiviert",
            },
        ),
    )


_register_audit()
