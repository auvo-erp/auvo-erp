"""Datenschutz: Anfragen von Betroffenen, Löschliste und Einstellungen je Mandant."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..tenants.models import TenantScoped

REQUEST_KINDS = ("access", "erasure", "rectification", "objection", "other")
ERASURE_KINDS = ("deleted", "locked", "contact", "documents")


class PrivacyRequest(TenantScoped, Base):
    """Anfrage eines Betroffenen (Art. 15 bis 21 DSGVO) mit Eingang und Frist."""

    __tablename__ = "privacy_requests"
    __table_args__ = (
        CheckConstraint(f"kind IN {REQUEST_KINDS}", name="ck_privacy_requests_kind"),
        CheckConstraint("due_on >= received_on", name="ck_privacy_requests_due"),
    )
    # Anfragen dürfen auch zu gesperrten Kunden entstehen (siehe locks.py)
    allow_locked_party = True

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL"), index=True
    )
    # Wer gefragt hat; wird beim Löschen des Kunden geleert
    requester: Mapped[str | None] = mapped_column(String(200))
    received_on: Mapped[date] = mapped_column(Date, nullable=False)
    due_on: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    done_on: Mapped[date | None] = mapped_column(Date)
    result: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PrivacyErasure(TenantScoped, Base):
    """Löschliste ohne Namen: was gelöscht oder gesperrt wurde, um es nach dem Einspielen einer
    älteren Sicherung zu wiederholen. Nur `places` lässt sich später noch ändern (Trigger)."""

    __tablename__ = "privacy_erasures"
    __table_args__ = (
        CheckConstraint(f"kind IN {ERASURE_KINDS}", name="ck_privacy_erasures_kind"),
        CheckConstraint(
            "(kind = 'contact') = (contact_id IS NOT NULL)", name="ck_privacy_erasures_contact"
        ),
    )
    allow_locked_party = True

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # ohne Fremdschlüssel: der Kunde ist danach weg
    party_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True, nullable=False)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    party_number: Mapped[str] = mapped_column(String(32), nullable=False)
    # damit der Import aus Dolibarr ihn nicht wieder anlegt
    dolibarr_id: Mapped[int | None] = mapped_column(Integer)
    counts: Mapped[dict[str, int]] = mapped_column(
        JSONB, server_default=text("'{}'"), nullable=False
    )
    # weitere Speicherorte (z. B. Netzlaufwerk) → dort erledigt?
    places: Mapped[dict[str, bool]] = mapped_column(
        JSONB, server_default=text("'{}'"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PrivacySettings(TenantScoped, Base):
    """Angaben für die Auskunft, weitere Orte mit Kundendaten und Fristen (seit 0.71)."""

    __tablename__ = "privacy_settings"
    __table_args__ = (
        CheckConstraint(
            "document_years BETWEEN 8 AND 30 AND letter_years BETWEEN 6 AND 30 "
            "AND contact_years BETWEEN 1 AND 30",
            name="ck_privacy_settings_years",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"), server_default=text("auvo_current_tenant()"), primary_key=True
    )
    recipients: Mapped[str] = mapped_column(Text, nullable=False)
    authority: Mapped[str] = mapped_column(Text, nullable=False)
    places: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # Jahre ab Ende des Kalenderjahres; Untergrenzen sind gesetzlich
    document_years: Mapped[int] = mapped_column(Integer, server_default=text("8"), nullable=False)
    letter_years: Mapped[int] = mapped_column(Integer, server_default=text("6"), nullable=False)
    # Kontakte ohne Auftrag: Jahre seit dem letzten Kontakt
    contact_years: Mapped[int] = mapped_column(Integer, server_default=text("3"), nullable=False)
    # eigene Ergänzungen im Verarbeitungsverzeichnis
    register_notes: Mapped[str | None] = mapped_column(Text)
