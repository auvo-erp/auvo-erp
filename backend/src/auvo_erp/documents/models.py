"""Firmendaten je Mandant und Dokumentvorlagen."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..tenants.models import TenantScoped

# Standard für den Hinweis im Beleg, wenn der Mandant Kleinunternehmer ist
SMALL_BUSINESS_NOTE = "Gemäß § 19 UStG wird keine Umsatzsteuer berechnet."


class CompanySettings(TenantScoped, Base):
    """Firmendaten des Mandanten für Belege: Anschrift, Steuer, Bank, Logo (eine Zeile)."""

    __tablename__ = "company_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"),
        server_default=text("auvo_current_tenant()"),
        primary_key=True,
    )
    company_name: Mapped[str | None] = mapped_column(String(200))
    street: Mapped[str | None] = mapped_column(String(200))
    street2: Mapped[str | None] = mapped_column(String(200))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    city: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str] = mapped_column(String(2), server_default=text("'DE'"), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(50))
    fax: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(254))
    website: Mapped[str | None] = mapped_column(String(200))
    # Inhaber bzw. Geschäftsführung
    managers: Mapped[str | None] = mapped_column(String(200))
    tax_number: Mapped[str | None] = mapped_column(String(30))
    vat_id: Mapped[str | None] = mapped_column(String(20))
    register_court: Mapped[str | None] = mapped_column(String(100))
    register_number: Mapped[str | None] = mapped_column(String(50))
    bank_holder: Mapped[str | None] = mapped_column(String(70))
    bank_name: Mapped[str | None] = mapped_column(String(100))
    iban: Mapped[str | None] = mapped_column(String(34))
    bic: Mapped[str | None] = mapped_column(String(11))
    small_business: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    # None = Standardtext SMALL_BUSINESS_NOTE
    small_business_note: Mapped[str | None] = mapped_column(String(500))
    logo_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DocumentTemplate(TenantScoped, Base):
    """ODT-Vorlage für eine Belegart (z. B. "letter", "rechnungen.rechnung")."""

    __tablename__ = "document_templates"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="ck_document_templates_name"),
        # Je Belegart höchstens eine aktive Standardvorlage
        Index(
            "uq_document_templates_default",
            "tenant_id",
            "kind",
            unique=True,
            postgresql_where=text("is_default AND archived_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


COMPANY_LABELS = {
    "company_name": "Firmenname",
    "street": "Straße",
    "street2": "Adresszusatz",
    "postal_code": "PLZ",
    "city": "Ort",
    "country": "Land",
    "phone": "Telefon",
    "fax": "Fax",
    "email": "E-Mail",
    "website": "Webseite",
    "managers": "Inhaber/Geschäftsführung",
    "tax_number": "Steuernummer",
    "vat_id": "USt-IdNr.",
    "register_court": "Registergericht",
    "register_number": "Registernummer",
    "bank_holder": "Kontoinhaber",
    "bank_name": "Bank",
    "iban": "IBAN",
    "bic": "BIC",
    "small_business": "Kleinunternehmer",
    "small_business_note": "Hinweis Kleinunternehmer",
    "logo_file_id": "Logo",
    "kind": "Belegart",
    "name": "Name",
    "is_default": "Standard",
    "notes": "Notiz",
    "archived_at": "Archiviert",
}


def _register_audit() -> None:
    from ..audit.service import AuditSpec, audited

    audited(
        CompanySettings,
        AuditSpec(
            action="company",
            noun="Firmendaten",
            label=lambda c: c.company_name or "",
            entity=lambda c: ("company", c.tenant_id),
            labels=COMPANY_LABELS,
            exclude=frozenset({"updated_at"}),
        ),
    )
    audited(
        DocumentTemplate,
        AuditSpec(
            action="document_template",
            noun="Dokumentvorlage",
            label=lambda t: t.name,
            labels=COMPANY_LABELS,
            exclude=frozenset({"file_id", "created_by"}),
        ),
    )


_register_audit()
