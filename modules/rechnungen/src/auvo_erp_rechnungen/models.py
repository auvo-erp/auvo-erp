"""Datenmodell Rechnungen: Rechnungen mit Positionen, Abzüge von Abschlägen, Zahlungen,
Textbausteine.

Arten: Rechnung, Abschlagsrechnung, Schlussrechnung (zieht Abschläge ab), Storno (spiegelt
eine festgeschriebene Rechnung mit negativen Mengen). Ablauf: Entwurf (ohne Nummer, änderbar,
löschbar) → Festschreiben (Nummer, PDF mit Prüfsumme, danach unveränderbar) → offen,
teilweise bezahlt, bezahlt; storniert über einen Storno-Beleg.

GoBD: Festgeschriebene Rechnungen (`finalized_at` gesetzt) schützt zusätzlich ein Trigger in
der Datenbank (Migration r001): an der Rechnung ändern sich nur Status, Zahlungsstand,
Versand, Storno-Zeitpunkt und Notizen; Positionen und Abzüge gar nicht; löschen nie.
"""

import uuid
from datetime import UTC, date, datetime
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

KINDS = ("invoice", "advance", "final", "cancellation", "credit_note")
STATUSES = ("draft", "open", "partial", "paid", "cancelled")
LINE_KINDS = ("item", "free", "text", "heading", "subtotal")
# offset: Verrechnung zwischen Rechnungskorrektur und Rechnung (immer paarweise)
# Ausbuchung eines Restbetrags (seit 0.4): Skonto, Forderungsausfall, Sonstiges; zählen wie
# Zahlungen zum Ausgleich, sind aber kein Geldeingang
WRITE_OFFS = ("skonto", "bad_debt", "write_off")
PAYMENT_METHODS = ("transfer", "cash", "card", "paypal", "other", "offset", *WRITE_OFFS)
TEXT_KINDS = ("intro", "closing", "line")
# E-Rechnung (seit 0.8): Format je Rechnung, leer = wie beim Kunden
EINVOICE_FORMATS = ("pdf", "zugferd", "xrechnung")
# Dateien zur Rechnung aus anderen Modulen: E-Rechnung (z. B. XRechnung-XML), Prüfbericht
FILE_ROLES = ("einvoice", "report")
# Nachweise (seit 0.98): Gelangensbestätigung o. Ä. (EU), Ausfuhrnachweis (Drittland), Sonstiges
PROOF_KINDS = ("entry", "export", "other")


def _in(values) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def _money(nullable: bool = False, scale: int = 2):
    if nullable:
        return mapped_column(Numeric(14, scale))
    return mapped_column(Numeric(14, scale), server_default=text("0"), nullable=False)


class Invoice(TenantScoped, Base):
    __tablename__ = "rechnungen_invoices"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(KINDS)}", name="ck_rechnungen_invoices_kind"),
        CheckConstraint(f"status IN {_in(STATUSES)}", name="ck_rechnungen_invoices_status"),
        CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_rechnungen_invoices_discount",
        ),
        # festgeschrieben = mit Nummer (und umgekehrt)
        CheckConstraint(
            "(finalized_at IS NULL) = (number IS NULL)", name="ck_rechnungen_invoices_number"
        ),
        # Skonto: Satz und Frist gemeinsam
        CheckConstraint(
            "(skonto_percent IS NULL) = (skonto_days IS NULL)"
            " AND (skonto_percent IS NULL OR (skonto_percent > 0 AND skonto_percent < 100))"
            " AND (skonto_days IS NULL OR skonto_days > 0)",
            name="ck_rechnungen_invoices_skonto",
        ),
        CheckConstraint(
            f"einvoice_format IN {_in(EINVOICE_FORMATS)}",
            name="ck_rechnungen_invoices_einvoice_format",
        ),
        UniqueConstraint("tenant_id", "number", name="uq_rechnungen_invoices_number"),
        UniqueConstraint("tenant_id", "dolibarr_id", name="uq_rechnungen_invoices_dolibarr_id"),
        Index("ix_rechnungen_invoices_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str | None] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20), server_default=text("'invoice'"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), server_default=text("'draft'"), nullable=False)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    invoice_date: Mapped[date] = mapped_column(
        Date, server_default=func.current_date(), nullable=False
    )
    # Leistungsdatum bzw. Beginn des Leistungszeitraums (§ 14 Abs. 4 Nr. 6 UStG)
    service_date: Mapped[date] = mapped_column(Date, nullable=False)
    service_date_end: Mapped[date | None] = mapped_column(Date)
    payment_terms_days: Mapped[int] = mapped_column(
        Integer, server_default=text("14"), nullable=False
    )
    due_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    # Skonto (seit 0.4): Prozent bei Zahlung binnen Tagen ab Rechnungsdatum; mit dem
    # Festschreiben unveränderbar
    skonto_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    skonto_days: Mapped[int | None] = mapped_column(Integer)
    customer_reference: Mapped[str | None] = mapped_column(String(100))
    subject: Mapped[str | None] = mapped_column(String(200))
    intro: Mapped[str | None] = mapped_column(Text)
    closing: Mapped[str | None] = mapped_column(Text)
    discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), server_default=text("0"), nullable=False
    )
    # Summen beim Speichern berechnet (brutto, Steuer herausgerechnet)
    total_gross: Mapped[Decimal] = _money()
    total_net: Mapped[Decimal] = _money()
    total_vat: Mapped[Decimal] = _money()
    # Schlussrechnung: Summe der abgezogenen Abschläge (brutto)
    deducted_gross: Mapped[Decimal] = _money()
    # zu zahlen = total_gross − deducted_gross; bezahlt = Summe der Zahlungen
    amount_due: Mapped[Decimal] = _money()
    paid_amount: Mapped[Decimal] = _money()
    small_business: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    # ohne Umsatzsteuer (seit 0.96): eu | export | reverse | exempt, bei „exempt“ mit Grund
    tax_case: Mapped[str | None] = mapped_column(String(20))
    tax_reason: Mapped[str | None] = mapped_column(String(200))
    # USt-IdNr. des Kunden beim Festschreiben, für die Zusammenfassende Meldung (seit 0.98)
    vat_id: Mapped[str | None] = mapped_column(String(20))
    # Teilrechnung (seit 0.100): Art „invoice“ über einen Teil der Mengen des Auftrags
    partial: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )
    custom: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    # Herkunft (Modul Aufträge, ohne Fremdschlüssel) und Nummer als Kopie
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    order_number: Mapped[str | None] = mapped_column(String(40))
    # Storno: die aufgehobene Rechnung; Rechnungskorrektur: die korrigierte Rechnung
    cancels_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"), index=True
    )
    # beim Festschreiben gespeichertes PDF und seine Prüfsumme (SHA-256)
    pdf_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT")
    )
    pdf_sha256: Mapped[str | None] = mapped_column(String(64))
    # Altbeleg (z. B. aus Dolibarr übernommen)
    legacy: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    dolibarr_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Mahnwesen (seit 0.2): erreichte Stufe, Datum der letzten Mahnung, Mahnsperre mit Grund
    dunning_level: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    last_dunned_at: Mapped[date | None] = mapped_column(Date)
    dunning_block: Mapped[str | None] = mapped_column(String(200))
    # E-Rechnung (seit 0.8): Format für diese Rechnung (leer = wie beim Kunden) und
    # abweichende Leitweg-ID (z. B. andere Dienststelle); mit dem Festschreiben gesperrt
    einvoice_format: Mapped[str | None] = mapped_column(String(20))
    leitweg_id: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    lines: Mapped[list["InvoiceLine"]] = relationship(
        cascade="all, delete-orphan", order_by="InvoiceLine.position"
    )
    deductions: Mapped[list["Deduction"]] = relationship(
        cascade="all, delete-orphan",
        order_by="Deduction.position",
        foreign_keys="Deduction.invoice_id",
    )
    payments: Mapped[list["Payment"]] = relationship(
        order_by="Payment.paid_on", viewonly=True, foreign_keys="Payment.invoice_id"
    )
    files: Mapped[list["InvoiceFile"]] = relationship(
        order_by="InvoiceFile.created_at", viewonly=True, foreign_keys="InvoiceFile.invoice_id"
    )
    proofs: Mapped[list["InvoiceProof"]] = relationship(
        order_by="InvoiceProof.created_at", viewonly=True
    )


class InvoiceLine(TenantScoped, Base):
    __tablename__ = "rechnungen_lines"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(LINE_KINDS)}", name="ck_rechnungen_lines_kind"),
        CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_rechnungen_lines_discount",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_number: Mapped[str | None] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), server_default=text("0"), nullable=False
    )
    unit: Mapped[str | None] = mapped_column(String(3))
    unit_price_gross: Mapped[Decimal] = _money(scale=4)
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
    # Teilrechnung (seit 0.100): Position im Auftrag (ohne Fremdschlüssel) und die Mengen je
    # Lieferschein, die sie abrechnet: {Beleg-ID: "3.000"}
    order_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    deliveries: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    total_gross: Mapped[Decimal | None] = _money(nullable=True)


class Deduction(TenantScoped, Base):
    """Abgezogene Abschlagsrechnung in einer Schlussrechnung (Beträge als Kopie)."""

    __tablename__ = "rechnungen_deductions"
    __table_args__ = (
        UniqueConstraint("invoice_id", "advance_id", name="uq_rechnungen_deductions_advance"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    advance_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    advance_number: Mapped[str] = mapped_column(String(40), nullable=False)
    advance_date: Mapped[date] = mapped_column(Date, nullable=False)
    gross: Mapped[Decimal] = _money()
    net: Mapped[Decimal] = _money()
    vat: Mapped[Decimal] = _money()


class InvoiceFile(TenantScoped, Base):
    """Datei zur Rechnung aus einem anderen Modul (seit 0.8), z. B. die XRechnung als XML oder
    der Prüfbericht. Nur anfügbar (Trigger, Migration r006), mit Prüfsumme wie das PDF."""

    __tablename__ = "rechnungen_invoice_files"
    __table_args__ = (
        CheckConstraint(f"role IN {_in(FILE_ROLES)}", name="ck_rechnungen_invoice_files_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    # Modul, das die Datei geliefert hat (z. B. erechnung)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # beim Versand per Mail mitschicken
    send: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    # Zeitpunkt je Datei: now() der Datenbank gilt für die ganze Transaktion, zugleich angelegte
    # Dateien stünden sonst in zufälliger Reihenfolge
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )


class InvoiceProof(TenantScoped, Base):
    """Nachweis, dass eine steuerfreie Lieferung im Ausland angekommen ist (seit 0.98, §§ 9 bis 11
    und 17a bis 17d UStDV). Kommt erst nach der Rechnung, darf deshalb jederzeit dazu."""

    __tablename__ = "rechnungen_proofs"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(PROOF_KINDS)}", name="ck_rechnungen_proofs_kind"),
        UniqueConstraint("invoice_id", "sha256", name="uq_rechnungen_proofs_content"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Payment(TenantScoped, Base):
    """Zahlungseingang, von Hand erfasst oder aus einem anderen Modul (z. B. Kontoauszug)."""

    __tablename__ = "rechnungen_payments"
    __table_args__ = (
        CheckConstraint(f"method IN {_in(PAYMENT_METHODS)}", name="ck_rechnungen_payments_method"),
        CheckConstraint("amount <> 0", name="ck_rechnungen_payments_amount"),
        CheckConstraint(
            "(source IS NULL) = (source_ref IS NULL)", name="ck_rechnungen_payments_source"
        ),
        Index("ix_rechnungen_payments_source", "source", "source_ref"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = _money()
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str | None] = mapped_column(String(200))
    # Verrechnung (method "offset"): der andere Beleg; die Gegenbuchung steht dort
    related_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT")
    )
    # Herkunft (seit 0.5): Modul-ID und dessen Bezug, z. B. ("bank", <ID der Bankbuchung>)
    source: Mapped[str | None] = mapped_column(String(40))
    source_ref: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class InvoiceTextBlock(TenantScoped, Base):
    """Textbaustein für Einleitung, Schluss oder Positionen."""

    __tablename__ = "rechnungen_texts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_rechnungen_texts_name"),
        CheckConstraint(f"kind IN {_in(TEXT_KINDS)}", name="ck_rechnungen_texts_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- Mahnwesen ----------

DUNNING_STATUSES = ("draft", "issued", "cancelled")


class DunningLevel(TenantScoped, Base):
    """Mahnstufe je Mandant: 1 = Zahlungserinnerung, 2 = 1. Mahnung … (Standard beim ersten
    Aufruf angelegt). `days`: Tage nach Fälligkeit (Stufe 1) bzw. nach der vorigen Mahnung."""

    __tablename__ = "rechnungen_dunning_levels"
    __table_args__ = (
        UniqueConstraint("tenant_id", "level", name="uq_rechnungen_dunning_levels_level"),
        CheckConstraint("level >= 1 AND level <= 9", name="ck_rechnungen_dunning_levels_level"),
        CheckConstraint(
            "days >= 0 AND deadline_days >= 0", name="ck_rechnungen_dunning_levels_days"
        ),
        CheckConstraint("fee >= 0", name="ck_rechnungen_dunning_levels_fee"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    deadline_days: Mapped[int] = mapped_column(Integer, nullable=False)
    fee: Mapped[Decimal] = _money()
    interest: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    flat_fee: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    intro: Mapped[str | None] = mapped_column(Text)
    closing: Mapped[str | None] = mapped_column(Text)


class BaseRate(TenantScoped, Base):
    """Basiszinssatz nach § 247 BGB ab einem Datum (ändert sich zum 1.1. und 1.7.)."""

    __tablename__ = "rechnungen_base_rates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "valid_from", name="uq_rechnungen_base_rates_valid_from"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)


class Dunning(TenantScoped, Base):
    """Mahnung an einen Kunden über eine oder mehrere Rechnungen derselben Stufe. Entwurf →
    ausgestellt (Nummer, PDF mit Prüfsumme, danach unveränderbar; Trigger) → ggf. storniert."""

    __tablename__ = "rechnungen_dunnings"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(DUNNING_STATUSES)}", name="ck_rechnungen_dunnings_status"),
        CheckConstraint(
            "(issued_at IS NULL) = (number IS NULL)", name="ck_rechnungen_dunnings_number"
        ),
        UniqueConstraint("tenant_id", "number", name="uq_rechnungen_dunnings_number"),
        Index("ix_rechnungen_dunnings_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), server_default=text("'draft'"), nullable=False)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    level_name: Mapped[str] = mapped_column(String(100), nullable=False)
    dunning_date: Mapped[date] = mapped_column(Date, nullable=False)
    deadline: Mapped[date] = mapped_column(Date, nullable=False)
    intro: Mapped[str | None] = mapped_column(Text)
    closing: Mapped[str | None] = mapped_column(Text)
    open_total: Mapped[Decimal] = _money()
    interest_total: Mapped[Decimal] = _money()
    flat_fee_total: Mapped[Decimal] = _money()
    fee: Mapped[Decimal] = _money()
    total: Mapped[Decimal] = _money()
    # Privatperson (5 Prozentpunkte, keine Pauschale) oder Unternehmer (9), Stand der Mahnung
    consumer: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    pdf_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT")
    )
    pdf_sha256: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    items: Mapped[list["DunningItem"]] = relationship(
        cascade="all, delete-orphan", order_by="DunningItem.position"
    )


class DunningItem(TenantScoped, Base):
    """Gemahnte Rechnung mit offenem Betrag, Zinsen und Pauschale (Werte als Kopie)."""

    __tablename__ = "rechnungen_dunning_items"
    __table_args__ = (
        UniqueConstraint("dunning_id", "invoice_id", name="uq_rechnungen_dunning_items_invoice"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dunning_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rechnungen_dunnings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(40), nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_due: Mapped[Decimal] = _money()
    paid_amount: Mapped[Decimal] = _money()
    open_amount: Mapped[Decimal] = _money()
    # Verzugszinsen ab (Tag nach der ersten Mahnung), Tage und Betrag
    interest_from: Mapped[date | None] = mapped_column(Date)
    interest_days: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    interest: Mapped[Decimal] = _money()
    flat_fee: Mapped[Decimal] = _money()


# ---------- Audit-Log ----------

LABELS = {
    "tax_case": "Ohne Umsatzsteuer",
    "tax_reason": "Grund der Steuerbefreiung",
    "number": "Nummer",
    "kind": "Art",
    "status": "Status",
    "party_id": "Kunde",
    "contact_id": "Ansprechpartner",
    "invoice_date": "Rechnungsdatum",
    "service_date": "Leistungsdatum",
    "service_date_end": "Leistung bis",
    "payment_terms_days": "Zahlungsziel (Tage)",
    "due_date": "Fällig am",
    "customer_reference": "Bestellnummer des Kunden",
    "einvoice_format": "E-Rechnungsformat",
    "leitweg_id": "Leitweg-ID (abweichend)",
    "subject": "Betreff",
    "intro": "Einleitung",
    "closing": "Schlusstext",
    "discount_percent": "Rabatt %",
    "total_gross": "Summe brutto",
    "amount_due": "Zu zahlen",
    "paid_amount": "Bezahlt",
    "notes": "Notizen",
    "finalized_at": "Festgeschrieben",
    "sent_at": "Versendet",
    "cancelled_at": "Storniert",
    "paid_on": "Zahlungsdatum",
    "amount": "Betrag",
    "method": "Zahlungsart",
    "note": "Notiz",
    "source": "Herkunft",
    "source_ref": "Bezug der Herkunft",
    "name": "Bezeichnung",
    "text": "Text",
    "archived_at": "Archiviert",
    "dunning_level": "Mahnstufe",
    "last_dunned_at": "Zuletzt gemahnt",
    "dunning_block": "Mahnsperre",
    "level": "Stufe",
    "level_name": "Stufe",
    "dunning_date": "Mahndatum",
    "deadline": "Neue Frist",
    "fee": "Mahngebühr",
    "total": "Gesamtbetrag",
    "issued_at": "Ausgestellt",
    "days": "Tage",
    "deadline_days": "Frist (Tage)",
    "interest": "Verzugszinsen",
    "flat_fee": "Pauschale 40 €",
    "valid_from": "Gültig ab",
    "rate": "Basiszinssatz",
}

audited(
    Invoice,
    AuditSpec(
        action="rechnungen.invoice",
        noun="Rechnung",
        label=lambda i: i.number or "Entwurf",
        entity_type="rechnungen.invoice",
        labels=LABELS,
        exclude=frozenset(
            {
                "total_net",
                "total_vat",
                "deducted_gross",
                "partial",
                "small_business",
                "created_by",
                "order_id",
                "order_number",
                "cancels_id",
                "pdf_file_id",
                "pdf_sha256",
                "legacy",
                "dolibarr_id",
            }
        ),
    ),
)
audited(
    Payment,
    AuditSpec(
        action="rechnungen.payment",
        noun="Zahlung",
        label=lambda p: f"{p.amount} € am {p.paid_on}",
        entity=lambda p: ("rechnungen.invoice", p.invoice_id),
        labels=LABELS,
        exclude=frozenset({"invoice_id", "created_by"}),
    ),
)
audited(
    InvoiceTextBlock,
    AuditSpec(
        action="rechnungen.text",
        noun="Textbaustein",
        label=lambda t: t.name,
        entity_type="rechnungen.text",
        labels=LABELS,
    ),
)
audited(
    Dunning,
    AuditSpec(
        action="rechnungen.dunning",
        noun="Mahnung",
        label=lambda d: d.number or "Entwurf",
        entity_type="rechnungen.dunning",
        labels=LABELS,
        exclude=frozenset(
            {
                "open_total",
                "interest_total",
                "flat_fee_total",
                "consumer",
                "pdf_file_id",
                "pdf_sha256",
                "created_by",
                "party_id",
                "contact_id",
                "intro",
                "closing",
            }
        ),
    ),
)
audited(
    DunningLevel,
    AuditSpec(
        action="rechnungen.dunning_level",
        noun="Mahnstufe",
        label=lambda x: x.name,
        entity_type="rechnungen.dunning_level",
        labels=LABELS,
    ),
)
audited(
    BaseRate,
    AuditSpec(
        action="rechnungen.base_rate",
        noun="Basiszinssatz",
        label=lambda x: f"ab {x.valid_from}",
        entity_type="rechnungen.base_rate",
        labels=LABELS,
    ),
)
