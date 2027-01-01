"""Datenmodell Rechnungsimport: ein Eintrag je eingelesener Datei (Upload oder Mailanhang).

Die Datei liegt verschlüsselt in der Dateiablage des Kerns, bis sie übernommen ist (dann gehört
eine eigene Kopie zum Entwurf in den Eingangsrechnungen und unsere wird gelöscht) oder der
Löschlauf sie nach Frist entfernt. `invoice_id` zeigt auf den Beleg in den Eingangsrechnungen
(ohne Fremdschlüssel: Tabellen anderer Module sind tabu).
"""

import uuid
from datetime import datetime
from decimal import Decimal

from auvo_erp.core_api import Base, TenantScoped
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

# mail: Rechnungspostfach; inbox: aus dem persönlichen Posteingang übernommen (seit 0.77)
SOURCES = ("upload", "mail", "inbox")
# pending: noch nicht ausgewertet; imported: Entwurf angelegt; duplicate: Beleg gibt es schon
# (gleiche Datei oder gleiche Nummer und Betrag); unrecognized: keine Rechnung erkannt;
# error: Auswertung oder Übernahme gescheitert
STATUSES = ("pending", "imported", "duplicate", "unrecognized", "error")
DUPLICATE_REASONS = ("file", "number")


def _in(values) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class PurchaseImport(TenantScoped, Base):
    __tablename__ = "ei_imports"
    __table_args__ = (
        CheckConstraint(f"source IN {_in(SOURCES)}", name="ck_ei_imports_source"),
        CheckConstraint(f"status IN {_in(STATUSES)}", name="ck_ei_imports_status"),
        CheckConstraint(
            f"duplicate_reason IS NULL OR duplicate_reason IN {_in(DUPLICATE_REASONS)}",
            name="ck_ei_imports_duplicate_reason",
        ),
        CheckConstraint(
            "(status = 'duplicate') = (duplicate_reason IS NOT NULL)",
            name="ck_ei_imports_duplicate",
        ),
        # dieselbe Datei nur einmal in der Liste
        UniqueConstraint("tenant_id", "sha256", name="uq_ei_imports_sha256"),
        Index("ix_ei_imports_created", "tenant_id", "created_at"),
        Index("ix_ei_imports_message", "tenant_id", "message_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(10))
    # bei Mails: Absender, Betreff, Message-ID, Eingang laut Mail
    mail_from: Mapped[str | None] = mapped_column(String(300))
    mail_subject: Mapped[str | None] = mapped_column(String(300))
    message_id: Mapped[str | None] = mapped_column(String(300))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Mail im Modul Posteingang (ohne Fremdschlüssel). `message_id` bleibt dort leer: Daran
    # erkennt das Rechnungspostfach ganze Mails, hier kommen Anhänge aber einzeln
    inbox_message_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    filename: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    # gelöscht nach der Übernahme bzw. nach Frist
    file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("files.id", ondelete="SET NULL")
    )
    # weitere Dateien derselben Mail, die zum Beleg gehören (z. B. PDF zur XRechnung):
    # [{"file_id", "filename", "sha256"}]
    attachments: Mapped[list] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    format: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default=text("'pending'")
    )
    duplicate_reason: Mapped[str | None] = mapped_column(String(10))
    message: Mapped[str | None] = mapped_column(Text)
    # erkannt (für die Liste)
    supplier_name: Mapped[str | None] = mapped_column(String(200))
    invoice_number: Mapped[str | None] = mapped_column(String(60))
    total_gross: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
