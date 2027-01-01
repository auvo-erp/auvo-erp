"""Datenmodell Angebote: Angebote mit Positionen, Textbausteine, Einstellungen je Mandant.

Ablauf: Entwurf (ohne Nummer, änderbar) → Freigegeben (Nummer, PDF gespeichert, gesperrt) →
Angenommen oder Abgelehnt. Änderungen nach der Freigabe nur als neue Version (Kopie); wird
sie freigegeben, gilt die alte als ersetzt. Abgelaufen ist ein freigegebenes Angebot, dessen
Gültigkeit vorbei ist (wird nicht gespeichert, sondern berechnet).

Positionen speichern Artikelangaben als Kopie; `item_id` verweist ohne Fremdschlüssel auf das
Modul Artikel (Tabellen anderer Module sind tabu).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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
from sqlalchemy.orm import Mapped, mapped_column, relationship

STATUSES = ("draft", "open", "accepted", "declined", "replaced")
LINE_KINDS = ("item", "free", "text", "heading", "subtotal")
TEXT_KINDS = ("intro", "closing", "line")


def _in(values) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class Quote(TenantScoped, Base):
    __tablename__ = "angebote_quotes"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(STATUSES)}", name="ck_angebote_quotes_status"),
        CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_angebote_quotes_discount",
        ),
        UniqueConstraint("tenant_id", "number", name="uq_angebote_quotes_number"),
        UniqueConstraint("tenant_id", "dolibarr_id", name="uq_angebote_quotes_dolibarr_id"),
        Index("ix_angebote_quotes_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # erst bei der Freigabe vergeben
    number: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), server_default=text("'draft'"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"), nullable=False)
    # Vorgänger bei „Neue Version“
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("angebote_quotes.id", ondelete="SET NULL"), index=True
    )
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    quote_date: Mapped[date] = mapped_column(
        Date, server_default=func.current_date(), nullable=False
    )
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    subject: Mapped[str | None] = mapped_column(String(200))
    intro: Mapped[str | None] = mapped_column(Text)
    closing: Mapped[str | None] = mapped_column(Text)
    discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), server_default=text("0"), nullable=False
    )
    # Summen beim Speichern berechnet (brutto, Steuer herausgerechnet)
    total_gross: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), server_default=text("0"), nullable=False
    )
    total_net: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), server_default=text("0"), nullable=False
    )
    total_vat: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), server_default=text("0"), nullable=False
    )
    # Kleinunternehmer zum Zeitpunkt der Berechnung
    small_business: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    # ohne Umsatzsteuer (seit 0.96): eu | export | reverse | exempt, bei „exempt“ mit Grund
    tax_case: Mapped[str | None] = mapped_column(String(20))
    tax_reason: Mapped[str | None] = mapped_column(String(200))
    custom: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    # PDF der Freigabe (unverändert aufbewahrt)
    pdf_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT")
    )
    dolibarr_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    lines: Mapped[list["QuoteLine"]] = relationship(
        cascade="all, delete-orphan", order_by="QuoteLine.position"
    )


class QuoteLine(TenantScoped, Base):
    __tablename__ = "angebote_lines"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(LINE_KINDS)}", name="ck_angebote_lines_kind"),
        CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_angebote_lines_discount",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    quote_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("angebote_quotes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # Artikel (Modul Artikel, ohne Fremdschlüssel) und Kopie seiner Angaben
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_number: Mapped[str | None] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), server_default=text("0"), nullable=False
    )
    unit: Mapped[str | None] = mapped_column(String(3))
    unit_price_gross: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), server_default=text("0"), nullable=False
    )
    # false: Preis aus dem Artikel (mit Staffel) beim Speichern
    price_manual: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), server_default=text("0"), nullable=False
    )
    tax_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), server_default=text("19"), nullable=False
    )
    # Leistung statt Ware (seit 0.96), zählt ohne Umsatzsteuer bei EU und Drittland
    is_service: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )
    # nach Kundenvorgabe angefertigt: Verbraucher können diese Position nicht widerrufen
    custom_made: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    total_gross: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))


class QuoteOnline(TenantScoped, Base):
    """Versand mit Link ins Kundenportal (seit 0.86)."""

    __tablename__ = "angebote_online"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    quote_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("angebote_quotes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sent_to: Mapped[str] = mapped_column(Text, nullable=False)
    # wer über die Antwort Bescheid bekommt
    notify_email: Mapped[str | None] = mapped_column(String(254))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class QuoteAnswer(TenantScoped, Base):
    """Antwort des Kunden im Portal, bleibt als Nachweis auch nach einer neuen Entscheidung."""

    __tablename__ = "angebote_answers"
    __table_args__ = (
        CheckConstraint("status IN ('accepted', 'declined')", name="ck_angebote_answers_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    quote_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("angebote_quotes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    consumer: Mapped[bool] = mapped_column(Boolean, nullable=False)
    total_gross: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    # Rechtstexte, die dabei galten: Art, Dateiname, Prüfsumme
    documents: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'"), nullable=False)
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class QuoteTextBlock(TenantScoped, Base):
    """Textbaustein für Einleitung, Schluss oder Positionen."""

    __tablename__ = "angebote_texts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_angebote_texts_name"),
        CheckConstraint(f"kind IN {_in(TEXT_KINDS)}", name="ck_angebote_texts_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- Audit-Log ----------

LABELS = {
    "tax_case": "Ohne Umsatzsteuer",
    "tax_reason": "Grund der Steuerbefreiung",
    "number": "Nummer",
    "status": "Status",
    "version": "Version",
    "party_id": "Kunde",
    "contact_id": "Ansprechpartner",
    "quote_date": "Angebotsdatum",
    "valid_until": "Gültig bis",
    "subject": "Betreff",
    "intro": "Einleitung",
    "closing": "Schlusstext",
    "discount_percent": "Rabatt %",
    "total_gross": "Summe brutto",
    "notes": "Notizen",
    "sent_at": "Versendet",
    "name": "Bezeichnung",
    "text": "Text",
    "kind": "Art",
    "archived_at": "Archiviert",
    "validity_days": "Gültigkeit (Tage)",
}

audited(
    Quote,
    AuditSpec(
        action="angebote.quote",
        noun="Angebot",
        label=lambda q: q.number or "Entwurf",
        entity_type="angebote.quote",
        labels=LABELS,
        exclude=frozenset(
            {
                "total_net",
                "total_vat",
                "small_business",
                "pdf_file_id",
                "replaces_id",
                "created_by",
                "finalized_at",
                "decided_at",
            }
        ),
    ),
)
audited(
    QuoteTextBlock,
    AuditSpec(
        action="angebote.text",
        noun="Textbaustein",
        label=lambda t: t.name,
        entity_type="angebote.text",
        labels=LABELS,
    ),
)
