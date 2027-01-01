"""Datenmodell der Voranmeldung: Festlegungen je Jahr, Einträge von Hand und Abgaben.

Die Werte werden wie bei der EÜR nicht gespeichert, sondern jedes Mal berechnet. Eine Abgabe hält
fest, was an das Finanzamt ging, damit spätere Änderungen auffallen.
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
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column


class VatYear(TenantScoped, Base):
    """Festlegungen ab einem Jahr; ohne eigene Zeile gelten die des letzten Jahres davor weiter
    (außer der Sondervorauszahlung)."""

    __tablename__ = "bh_vat_years"
    __table_args__ = (
        UniqueConstraint("tenant_id", "year", name="uq_bh_vat_years_year"),
        CheckConstraint("method IN ('ist', 'soll')", name="ck_bh_vat_years_method"),
        CheckConstraint(
            "interval IN ('month', 'quarter', 'none')", name="ck_bh_vat_years_interval"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    # ist: vereinnahmte Entgelte (§ 20 UStG), soll: vereinbarte Entgelte (§ 16 Abs. 1 UStG)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    # Dauerfristverlängerung (§ 46 UStDV)
    extension: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Sondervorauszahlung des Jahres (§ 47 UStDV), nur bei monatlicher Abgabe
    special_prepayment: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))


class VatEntry(TenantScoped, Base):
    """Eintrag von Hand in einem Zeitraum, z. B. private Entnahme oder Leistung nach § 13b."""

    __tablename__ = "bh_vat_entries"
    __table_args__ = (Index("ix_bh_vat_entries_period", "tenant_id", "year", "period"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    period: Mapped[int] = mapped_column(Integer, nullable=False)
    line: Mapped[int] = mapped_column(Integer, nullable=False)  # Zeile des Vordrucks
    base: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    tax: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    note: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class VatFiling(TenantScoped, Base):
    """Abgegebene Voranmeldung mit PDF, unveränderbar; eine berichtigte löst sie ab."""

    __tablename__ = "bh_vat_filings"
    __table_args__ = (Index("ix_bh_vat_filings_period", "tenant_id", "year", "period"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    # wie in ELSTER: 1 bis 12 = Monat, 41 bis 44 = Vierteljahr
    period: Mapped[int] = mapped_column(Integer, nullable=False)
    corrected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    values: Mapped[dict] = mapped_column(JSONB, nullable=False)  # {"81": "1000", "83": "190.00"}
    payment: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    preliminary: Mapped[bool] = mapped_column(Boolean, nullable=False)
    filed_on: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EcFiling(TenantScoped, Base):
    """Abgegebene Zusammenfassende Meldung (seit 0.98), unveränderbar; eine Berichtigung löst sie
    ab. Den Nachweis der Übermittlung liefert das Portal des BZSt."""

    __tablename__ = "bh_ec_filings"
    __table_args__ = (Index("ix_bh_ec_filings_period", "tenant_id", "year", "period"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    period: Mapped[int] = mapped_column(Integer, nullable=False)  # wie bei VatFiling
    corrected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # USt-IdNr. und Art → volle Euro: {"ATU12345678 L": "1000"}
    values: Mapped[dict] = mapped_column(JSONB, nullable=False)
    filed_on: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


audited(
    VatYear,
    AuditSpec(
        action="ustva.year",
        noun="Umsatzsteuer-Festlegung",
        label=lambda v: str(v.year),
        entity_type="ustva.year",
        labels={
            "year": "Jahr",
            "method": "Versteuerung",
            "interval": "Zeitraum",
            "extension": "Dauerfristverlängerung",
            "special_prepayment": "Sondervorauszahlung",
        },
    ),
)
audited(
    VatEntry,
    AuditSpec(
        action="ustva.entry",
        noun="Eintrag zur Voranmeldung",
        label=lambda v: f"{v.year}/{v.period} Zeile {v.line}",
        entity_type="ustva.entry",
        labels={
            "year": "Jahr",
            "period": "Zeitraum",
            "line": "Zeile",
            "base": "Bemessungsgrundlage",
            "tax": "Steuer",
            "note": "Notiz",
        },
    ),
)
audited(
    VatFiling,
    AuditSpec(
        action="ustva.filing",
        noun="Umsatzsteuer-Voranmeldung",
        label=lambda v: f"{v.year}/{v.period}",
        entity_type="ustva.filing",
        labels={
            "year": "Jahr",
            "period": "Zeitraum",
            "corrected": "Berichtigt",
            "payment": "Vorauszahlung",
            "preliminary": "Vorläufig",
            "filed_on": "Abgegeben am",
        },
        exclude=frozenset({"values"}),
    ),
)
audited(
    EcFiling,
    AuditSpec(
        action="ustva.ec_filing",
        noun="Zusammenfassende Meldung",
        label=lambda v: f"{v.year}/{v.period}",
        entity_type="ustva.ec_filing",
        labels={
            "year": "Jahr",
            "period": "Zeitraum",
            "corrected": "Berichtigt",
            "filed_on": "Abgegeben am",
        },
        exclude=frozenset({"values"}),
    ),
)
