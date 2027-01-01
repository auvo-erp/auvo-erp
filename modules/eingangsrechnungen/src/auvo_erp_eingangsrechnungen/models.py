"""Datenmodell Eingangsrechnungen: Belege von Lieferanten mit Positionen, Steuer je Satz laut
Beleg, Belegdateien und Zahlungen.

Arten: Rechnung und Gutschrift (Beträge immer positiv). Ablauf: Entwurf (änderbar, löschbar)
→ Buchen (interne Belegnummer, Belegdatei Pflicht, danach unveränderbar) → offen, teilweise
bezahlt, bezahlt; Erfassungsfehler nach dem Buchen: stornieren (mit Grund) und neu erfassen.

Maßgeblich sind die Beträge laut Beleg, nicht unsere Rechenregeln: Positionen tragen ihren
Betrag, die Steuer je Satz steht so in `ei_taxes`, wie sie auf dem Beleg steht.

GoBD: Gebuchte Belege (`booked_at` gesetzt) schützt zusätzlich ein Trigger (Migration e001):
am Beleg ändern sich nur Status, Zahlungsstand, Storno und Notiz; Positionen, Steuer und
Dateien gar nicht (Ausnahme seit 0.5: das Konto einer Position); löschen nie.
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

KINDS = ("invoice", "credit_note")
STATUSES = ("draft", "open", "partial", "paid", "cancelled")
# Woher die Artikelzuordnung einer Position kommt (seit 0.4)
ITEM_SOURCES = ("manual", "number", "ean", "learned")
# Woher das Konto einer Position kommt (seit 0.5)
# Umsatzsteuer, die nicht auf dem Beleg steht (seit 0.97, `taxcase.py`). Bei den ersten vier
# schuldet sie der Betrieb selbst, bei „import“ ist die Position die Einfuhrumsatzsteuer
OWED_CASES = ("eu_service", "eu_goods", "third_service", "domestic")
TAX_CASES = (*OWED_CASES, "import", "none")
ACCOUNT_SOURCES = ("manual", "item", "learned", "supplier", "default")
# offset: Verrechnung Gutschrift ↔ Rechnung (immer paarweise); skonto: Skonto-Abzug, zählt zum
# Ausgleich, ist aber kein Geldabfluss
PAYMENT_METHODS = ("transfer", "cash", "card", "paypal", "other", "offset", "skonto")
FILE_ROLES = ("original", "attachment")


def _in(values) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def _money(nullable: bool = False):
    if nullable:
        return mapped_column(Numeric(14, 2))
    return mapped_column(Numeric(14, 2), server_default=text("0"), nullable=False)


class PurchaseInvoice(TenantScoped, Base):
    """Rechnung oder Gutschrift eines Lieferanten."""

    __tablename__ = "ei_invoices"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(KINDS)}", name="ck_ei_invoices_kind"),
        CheckConstraint(f"status IN {_in(STATUSES)}", name="ck_ei_invoices_status"),
        # ab dem Buchen: ohne Lieferant aus dem Stamm (Kassenbon) steht der Name laut Beleg da
        CheckConstraint(
            "status = 'draft' OR party_id IS NOT NULL OR supplier_name IS NOT NULL",
            name="ck_ei_invoices_supplier",
        ),
        CheckConstraint("(status = 'draft') = (booked_at IS NULL)", name="ck_ei_invoices_booked"),
        CheckConstraint("(status = 'draft') = (number IS NULL)", name="ck_ei_invoices_number"),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="ck_ei_invoices_cancelled"
        ),
        CheckConstraint(
            "(skonto_percent IS NULL) = (skonto_days IS NULL)", name="ck_ei_invoices_skonto"
        ),
        CheckConstraint(
            "total_net >= 0 AND total_vat >= 0 AND total_gross >= 0", name="ck_ei_invoices_totals"
        ),
        UniqueConstraint("tenant_id", "number", name="uq_ei_invoices_number"),
        CheckConstraint(
            "paid_with IS NULL OR paid_with IN ('cash', 'card', 'paypal')",
            name="ck_ei_invoices_paid_with",
        ),
        Index("ix_ei_invoices_supplier_number", "tenant_id", "supplier_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str | None] = mapped_column(String(40))  # interne Belegnummer, ab Buchen
    kind: Mapped[str] = mapped_column(String(20), server_default=text("'invoice'"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), server_default=text("'draft'"), nullable=False)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), index=True
    )
    supplier_name: Mapped[str | None] = mapped_column(String(200))
    supplier_number: Mapped[str | None] = mapped_column(String(60))  # Nummer des Lieferanten
    invoice_date: Mapped[date | None] = mapped_column(Date)
    service_date: Mapped[date | None] = mapped_column(Date)
    service_date_end: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date, index=True)
    skonto_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    skonto_days: Mapped[int | None] = mapped_column(Integer)
    # Positionen netto (Rechnungen von Firmen) oder brutto (Kassenbons)
    prices_gross: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    total_net: Mapped[Decimal] = _money()
    total_vat: Mapped[Decimal] = _money()
    total_gross: Mapped[Decimal] = _money()
    paid_amount: Mapped[Decimal] = _money()
    iban: Mapped[str | None] = mapped_column(String(34))
    payment_reference: Mapped[str | None] = mapped_column(String(140))
    # Gutschrift zu dieser Rechnung (nur Hinweis, Verrechnung über Zahlungen „offset“)
    credit_for_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ei_invoices.id", ondelete="RESTRICT")
    )
    notes: Mapped[str | None] = mapped_column(Text)
    # Kleinbeleg (seit 0.66): womit er schon bezahlt ist; leer = normale Rechnung, noch zu zahlen
    paid_with: Mapped[str | None] = mapped_column(String(20))
    # Herkunft (seit 0.2): Modul-ID und dessen Bezug, z. B. ("rechnungsimport", Message-ID);
    # leer = von Hand erfasst
    source: Mapped[str | None] = mapped_column(String(40))
    source_ref: Mapped[str | None] = mapped_column(String(300))
    # Lieferant laut Beleg, wie ihn der Import erkannt hat (seit 0.2): Felder wie
    # `SupplierData`; Grundlage für „Als Lieferant anlegen“
    supplier_data: Mapped[dict | None] = mapped_column(JSONB)
    booked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    booked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    lines: Mapped[list["PurchaseLine"]] = relationship(
        back_populates="invoice",
        order_by="PurchaseLine.position",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    taxes: Mapped[list["PurchaseTax"]] = relationship(
        order_by="PurchaseTax.tax_rate.desc()", cascade="all, delete-orphan", lazy="selectin"
    )
    files: Mapped[list["PurchaseFile"]] = relationship(
        order_by="PurchaseFile.created_at", cascade="all, delete-orphan", lazy="selectin"
    )
    payments: Mapped[list["PurchasePayment"]] = relationship(
        foreign_keys="PurchasePayment.invoice_id",
        order_by="PurchasePayment.paid_on",
        lazy="selectin",
        viewonly=True,
    )


class PurchaseLine(TenantScoped, Base):
    """Position laut Beleg; `amount` ist ihr Betrag (netto oder brutto wie der Beleg)."""

    __tablename__ = "ei_lines"
    __table_args__ = (
        UniqueConstraint("invoice_id", "position", name="uq_ei_lines_position"),
        CheckConstraint(f"item_source IN {_in(ITEM_SOURCES)}", name="ck_ei_lines_item_source"),
        CheckConstraint("NOT (no_item AND item_id IS NOT NULL)", name="ck_ei_lines_no_item"),
        CheckConstraint(
            f"account_source IN {_in(ACCOUNT_SOURCES)}", name="ck_ei_lines_account_source"
        ),
        CheckConstraint(f"tax_case IN {_in(TAX_CASES)}", name="ck_ei_lines_tax_case"),
        CheckConstraint("tax_case IS NULL OR tax_rate = 0", name="ck_ei_lines_tax_case_rate"),
        CheckConstraint(
            f"(case_rate IS NOT NULL) = (tax_case IS NOT NULL AND tax_case IN {_in(OWED_CASES)})",
            name="ck_ei_lines_case_rate",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ei_invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    supplier_item_number: Mapped[str | None] = mapped_column(String(60))
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), server_default=text("1"), nullable=False
    )
    unit: Mapped[str | None] = mapped_column(String(3))  # UN/ECE-Code, z. B. C62, HUR
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    amount: Mapped[Decimal] = _money()
    gtin: Mapped[str | None] = mapped_column(String(14))  # EAN laut Beleg
    # Artikel aus dem Modul Artikel (ohne Fremdschlüssel: das Modul ist optional)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # ausdrücklich kein Artikel (Versand, Porto, Zuschläge)
    no_item: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    item_source: Mapped[str | None] = mapped_column(String(10))
    # Konto aus dem Modul Buchhaltung (seit 0.5); nach dem Buchen weiter änderbar (Trigger e004)
    account: Mapped[str | None] = mapped_column(String(8))
    account_source: Mapped[str | None] = mapped_column(String(10))
    # wer die Umsatzsteuer schuldet, die nicht auf dem Beleg steht, und der deutsche Satz dafür
    # (seit 0.97); nach dem Buchen weiter änderbar (Trigger e014)
    tax_case: Mapped[str | None] = mapped_column(String(20))
    case_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))

    invoice: Mapped[PurchaseInvoice] = relationship(back_populates="lines")


class PurchaseItemRule(TenantScoped, Base):
    """Gelernte Zuordnung je Lieferant: Bezeichnung einer Position (normalisiert) → Artikel oder
    ausdrücklich kein Artikel (`item_id` leer). Entsteht beim Buchen."""

    __tablename__ = "ei_item_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "party_id", "key", name="uq_ei_item_rules_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), index=True, nullable=False
    )
    key: Mapped[str] = mapped_column(String(300), nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PurchaseAccountRule(TenantScoped, Base):
    """Gelerntes Konto je Lieferant: Bezeichnung einer Position (normalisiert) → Konto; Schlüssel
    leer = häufigstes Konto des zuletzt gebuchten Belegs. Entsteht beim Buchen."""

    __tablename__ = "ei_account_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "party_id", "key", name="uq_ei_account_rules_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), index=True, nullable=False
    )
    key: Mapped[str] = mapped_column(String(300), nullable=False)
    account: Mapped[str] = mapped_column(String(8), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PurchaseTax(TenantScoped, Base):
    """Steuer je Satz laut Beleg: Netto und Steuer so, wie sie auf dem Beleg stehen."""

    __tablename__ = "ei_taxes"
    __table_args__ = (UniqueConstraint("invoice_id", "tax_rate", name="uq_ei_taxes_rate"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ei_invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    net: Mapped[Decimal] = _money()
    vat: Mapped[Decimal] = _money()


class PurchaseFile(TenantScoped, Base):
    """Belegdatei (PDF, XML, Bild) mit Prüfsumme; der Inhalt liegt in der Dateiablage des Kerns."""

    __tablename__ = "ei_files"
    __table_args__ = (
        CheckConstraint(f"role IN {_in(FILE_ROLES)}", name="ck_ei_files_role"),
        Index("ix_ei_files_sha256", "tenant_id", "sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ei_invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # Zeitpunkt je Datei: now() der Datenbank gilt für die ganze Transaktion, zugleich angelegte
    # Dateien stünden sonst in zufälliger Reihenfolge
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )


class PurchasePayment(TenantScoped, Base):
    """Zahlung an den Lieferanten (bzw. Erstattung bei Gutschriften), von Hand oder aus einem
    anderen Modul (z. B. Kontoauszug)."""

    __tablename__ = "ei_payments"
    __table_args__ = (
        CheckConstraint(f"method IN {_in(PAYMENT_METHODS)}", name="ck_ei_payments_method"),
        CheckConstraint("amount > 0", name="ck_ei_payments_amount"),
        CheckConstraint("(source IS NULL) = (source_ref IS NULL)", name="ck_ei_payments_source"),
        CheckConstraint(
            "(method = 'offset') = (related_invoice_id IS NOT NULL)", name="ck_ei_payments_offset"
        ),
        Index("ix_ei_payments_source", "source", "source_ref"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ei_invoices.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = _money()
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str | None] = mapped_column(String(200))
    # Verrechnung: der andere Beleg; die Gegenbuchung steht dort
    related_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ei_invoices.id", ondelete="RESTRICT")
    )
    # Herkunft: Modul-ID und dessen Bezug, z. B. ("bank", <ID der Bankbuchung>)
    source: Mapped[str | None] = mapped_column(String(40))
    source_ref: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PurchaseTransfer(TenantScoped, Base):
    """Vorbereitete Überweisung (GiroCode, seit 0.56): an einen Lieferanten, über einen oder
    mehrere Belege. Nur ein Vermerk gegen doppeltes Überweisen; die Zahlung entsteht erst mit dem
    Kontoauszug (Modul Bank) oder von Hand. Eigene Tabelle, weil gebuchte Belege unveränderbar
    sind."""

    __tablename__ = "ei_transfers"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_ei_transfers_amount"),
        CheckConstraint(
            "order_state IS NULL OR order_state IN ('pending', 'accepted')",
            name="ck_ei_transfers_order_state",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), index=True
    )
    recipient: Mapped[str] = mapped_column(String(70), nullable=False)
    iban: Mapped[str] = mapped_column(String(34), nullable=False)
    bic: Mapped[str | None] = mapped_column(String(11))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reference: Mapped[str] = mapped_column(String(140), nullable=False)
    # SEPA-Datei (pain.001, seit 0.57): Nachrichten-ID der Datei und gewünschtes Ausführungsdatum;
    # leer = nur GiroCode
    sepa_msg_id: Mapped[str | None] = mapped_column(String(35), index=True)
    execution_date: Mapped[date | None] = mapped_column(Date)
    # Sammelauftrag für FinTS (seit 0.95): gleiche Kennung = gemeinsam vorbereitet
    batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    # Über FinTS gesendet (Modul Bank, seit 0.88): pending = liegt bei der Bank oder unklar,
    # accepted = angenommen; leer = nicht gesendet oder abgelehnt
    order_state: Mapped[str | None] = mapped_column(String(10))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    items: Mapped[list["PurchaseTransferItem"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin"
    )


class PurchaseTransferItem(TenantScoped, Base):
    """Beleg einer vorbereiteten Überweisung; `amount` negativ bei Gutschriften, `skonto` der
    vorgeschlagene Abzug."""

    __tablename__ = "ei_transfer_items"
    __table_args__ = (
        UniqueConstraint("transfer_id", "invoice_id", name="uq_ei_transfer_items_invoice"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transfer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ei_transfers.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ei_invoices.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    skonto: Mapped[Decimal] = _money()


LABELS = {
    "number": "Belegnummer",
    "kind": "Art",
    "status": "Status",
    "party_id": "Lieferant",
    "supplier_name": "Lieferant laut Beleg",
    "supplier_number": "Rechnungsnummer des Lieferanten",
    "invoice_date": "Rechnungsdatum",
    "service_date": "Leistungsdatum",
    "service_date_end": "Leistungszeitraum bis",
    "due_date": "Fällig am",
    "skonto_percent": "Skonto %",
    "skonto_days": "Skontofrist",
    "prices_gross": "Preise brutto",
    "total_net": "Netto",
    "total_vat": "Umsatzsteuer",
    "total_gross": "Brutto",
    "paid_amount": "Bezahlt",
    "iban": "IBAN",
    "payment_reference": "Verwendungszweck",
    "credit_for_id": "Gutschrift zu",
    "notes": "Notiz",
    "paid_with": "Bezahlt mit",
    "supplier_data": "Lieferant laut Beleg (erkannt)",
    "booked_at": "Gebucht am",
    "cancelled_at": "Storniert am",
    "cancel_reason": "Grund der Stornierung",
    "paid_on": "Datum",
    "amount": "Betrag",
    "method": "Art",
    "note": "Notiz",
    "source": "Herkunft",
    "source_ref": "Bezug",
    "related_invoice_id": "Verrechnet mit",
    "recipient": "Empfänger",
    "bic": "BIC",
    "reference": "Verwendungszweck",
    "sepa_msg_id": "SEPA-Datei",
    "execution_date": "Ausführungsdatum",
}

audited(
    PurchaseInvoice,
    AuditSpec(
        action="eingangsrechnungen.invoice",
        noun="Eingangsrechnung",
        label=lambda i: i.number or i.supplier_number or "Entwurf",
        entity_type="eingangsrechnungen.invoice",
        labels=LABELS,
        exclude=frozenset({"created_by", "booked_by", "updated_at"}),
    ),
)
audited(
    PurchasePayment,
    AuditSpec(
        action="eingangsrechnungen.payment",
        noun="Zahlung",
        label=lambda p: f"{p.amount} € am {p.paid_on}",
        entity=lambda p: ("eingangsrechnungen.invoice", p.invoice_id),
        labels=LABELS,
        exclude=frozenset({"invoice_id", "created_by"}),
    ),
)
audited(
    PurchaseTransfer,
    AuditSpec(
        action="eingangsrechnungen.transfer",
        noun="Überweisung vorbereitet",
        label=lambda t: f"{t.amount} € an {t.recipient}",
        entity_type="eingangsrechnungen.transfer",
        labels=LABELS,
        exclude=frozenset({"created_by"}),
    ),
)
