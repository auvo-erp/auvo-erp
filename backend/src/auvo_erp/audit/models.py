"""Audit-Log: nur anfügbar (Trigger verhindert UPDATE und DELETE außer beim Aufräumen)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base

CATEGORIES = ("login", "access", "data")


class AuditEntry(Base):
    """Ein Ereignis. Kategorie bestimmt die Aufbewahrung:
    login = Anmeldungen (kurz), access = Benutzer und Rechte, data = Fachdaten (lang)."""

    __tablename__ = "audit_log"
    __table_args__ = (
        CheckConstraint("category IN ('login', 'access', 'data')", name="ck_audit_log_category"),
        Index("ix_audit_log_tenant_occurred", "tenant_id", "occurred_at"),
        Index("ix_audit_log_entity", "entity_type", "entity_id"),
    )

    # ID und Zeitpunkt aus Python: INSERT ohne RETURNING, denn RETURNING verlangt
    # Leserecht (SELECT-Policy) auf die neue Zeile, das z. B. ohne Mandant fehlt.
    __mapper_args__ = {"eager_defaults": False}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL: ohne Mandant (z. B. fehlgeschlagene Anmeldung mit unbekannter E-Mail)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenants.id"))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    # Wer: Benutzer-ID ohne Fremdschlüssel (Eintrag bleibt, auch wenn das Konto geht)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_label: Mapped[str | None] = mapped_column(String(254))
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    # Feld → [alt, neu]
    changes: Mapped[dict | None] = mapped_column(JSONB)
    ip: Mapped[str | None] = mapped_column(String(45))
