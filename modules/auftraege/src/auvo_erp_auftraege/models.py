"""Datenmodell Aufträge: Aufträge mit Positionen, gespeicherte Belege, Textbausteine.

Ablauf: Entwurf (ohne Nummer) → Bestätigt (Nummer, Auftragsbestätigung als PDF) → In Arbeit →
Erledigt; Storniert jederzeit vor „Erledigt“. Bestätigte Aufträge bleiben bis „Erledigt“ bzw.
„Storniert“ änderbar; jede versendete Auftragsbestätigung bzw. jeder Lieferschein wird als
eigenes PDF aufbewahrt (`OrderDocument`). Abgerechnet setzt das Rechnungsmodul über `public`.

Positionen speichern Artikelangaben als Kopie; `item_id` und `quote_id` verweisen ohne
Fremdschlüssel auf die Module Artikel und Angebote (Tabellen anderer Module sind tabu).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import (
    BigInteger,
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

STATUSES = ("draft", "confirmed", "in_progress", "done", "cancelled")
LINE_KINDS = ("item", "free", "text", "heading", "subtotal")
DOCUMENT_KINDS = ("confirmation", "delivery_note")
FILE_KINDS = ("print", "approval", "photo", "other")
APPROVAL_STATUSES = ("waiting", "approved", "changes", "withdrawn")
TEXT_KINDS = ("intro", "closing", "line")


def _in(values) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class Order(TenantScoped, Base):
    __tablename__ = "auftraege_orders"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(STATUSES)}", name="ck_auftraege_orders_status"),
        CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_auftraege_orders_discount",
        ),
        CheckConstraint("rest IN ('delivered', 'dropped')", name="ck_auftraege_orders_rest"),
        UniqueConstraint("tenant_id", "number", name="uq_auftraege_orders_number"),
        UniqueConstraint("tenant_id", "dolibarr_id", name="uq_auftraege_orders_dolibarr_id"),
        Index("ix_auftraege_orders_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # erst bei der Bestätigung vergeben
    number: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), server_default=text("'draft'"), nullable=False)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    # Lieferanschrift als Text (Kopie; leer: Rechnungsadresse des Kunden)
    delivery_address: Mapped[str | None] = mapped_column(Text)
    order_date: Mapped[date] = mapped_column(
        Date, server_default=func.current_date(), nullable=False
    )
    delivery_date: Mapped[date | None] = mapped_column(Date, index=True)
    # Bestellnummer bzw. Zeichen des Kunden
    customer_reference: Mapped[str | None] = mapped_column(String(100))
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
    small_business: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    # ohne Umsatzsteuer (seit 0.96): eu | export | reverse | exempt, bei „exempt“ mit Grund
    tax_case: Mapped[str | None] = mapped_column(String(20))
    tax_reason: Mapped[str | None] = mapped_column(String(200))
    custom: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    # Ordner mit den Originalen auf dem Netzlaufwerk (seit 0.83), nur als Text
    folder: Mapped[str | None] = mapped_column(String(500))
    # erledigt trotz offenem Rest (seit 0.84): delivered (gilt als geliefert) | dropped (entfällt)
    rest: Mapped[str | None] = mapped_column(String(10))
    # Herkunft (Modul Angebote, ohne Fremdschlüssel) und Nummer als Kopie
    quote_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    quote_number: Mapped[str | None] = mapped_column(String(40))
    # vom Rechnungsmodul gesetzt
    invoiced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dolibarr_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    lines: Mapped[list["OrderLine"]] = relationship(
        cascade="all, delete-orphan", order_by="OrderLine.position"
    )
    documents: Mapped[list["OrderDocument"]] = relationship(
        order_by="OrderDocument.created_at", viewonly=True
    )


class OrderLine(TenantScoped, Base):
    __tablename__ = "auftraege_lines"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(LINE_KINDS)}", name="ck_auftraege_lines_kind"),
        CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_auftraege_lines_discount",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_orders.id", ondelete="CASCADE"), index=True, nullable=False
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
    unit_price_gross: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), server_default=text("0"), nullable=False
    )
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
    # laut festgeschriebenen Teilrechnungen (seit 0.100), nur vom Rechnungsmodul gesetzt
    invoiced: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), server_default=text("0"), default=Decimal(0), nullable=False
    )
    total_gross: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))


class OrderDocument(TenantScoped, Base):
    """Aufbewahrter Beleg (PDF) zu einem Auftrag: Auftragsbestätigung oder Lieferschein.
    Unveränderbar bis auf Versand und Storno; `content_hash` erkennt, ob sich der Auftrag seitdem
    geändert hat. Lieferscheine tragen seit 0.84 eine Nummer und Mengen (`DeliveryLine`), siehe
    `deliveries.py`."""

    __tablename__ = "auftraege_documents"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(DOCUMENT_KINDS)}", name="ck_auftraege_documents_kind"),
        UniqueConstraint("order_id", "kind", "revision", name="uq_auftraege_documents_revision"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # Bestätigung: 1 = erste Fassung, 2 … = geänderte; Lieferschein: laufende Nummer im Auftrag
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # nur Lieferscheine ab 0.84, ältere bleiben ohne Nummer
    number: Mapped[str | None] = mapped_column(String(50))
    delivery_date: Mapped[date | None] = mapped_column(Date)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeliveryLine(TenantScoped, Base):
    """Gelieferte Menge einer Position auf einem Lieferschein (seit 0.84). Bezeichnung und Einheit
    als Kopie; `line_id` wird leer, wenn die Position nach einem Storno gelöscht wird."""

    __tablename__ = "auftraege_delivery_lines"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_documents.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("auftraege_lines.id", ondelete="SET NULL"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str | None] = mapped_column(String(200))
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(3))


class OrderFile(TenantScoped, Base):
    """Datei am Auftrag (seit 0.83): Vorlage, Freigabe, Foto. Kein Beleg, darf wieder weg."""

    __tablename__ = "auftraege_files"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(FILE_KINDS)}", name="ck_auftraege_files_kind"),
        UniqueConstraint("order_id", "sha256", name="uq_auftraege_files_content"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(127), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OrderApproval(TenantScoped, Base):
    """Freigabe (seit 0.85): eine Fassung mit Dateien, die der Kunde freigibt oder ablehnt.
    Gültig ist immer nur die neueste Fassung eines Auftrags."""

    __tablename__ = "auftraege_approvals"
    __table_args__ = (
        CheckConstraint(
            f"status IN {_in(APPROVAL_STATUSES)}", name="ck_auftraege_approvals_status"
        ),
        UniqueConstraint("order_id", "version", name="uq_auftraege_approvals_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_orders.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    # Empfänger des Links; leer: ohne Portal von Hand eingetragen
    sent_to: Mapped[str | None] = mapped_column(Text)
    # wer über die Antwort Bescheid bekommt
    notify_email: Mapped[str | None] = mapped_column(String(254))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_name: Mapped[str | None] = mapped_column(String(120))
    comment: Mapped[str | None] = mapped_column(Text)
    # Antwort selbst im Portal gegeben (sonst im ERP eingetragen, z. B. nach einem Anruf)
    via_portal: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    files: Mapped[list["OrderApprovalFile"]] = relationship(
        order_by="OrderApprovalFile.position", cascade="all, delete-orphan", passive_deletes=True
    )


class OrderApprovalFile(TenantScoped, Base):
    """Datei einer Fassung. Name und Prüfsumme bleiben, auch wenn die Datei später weg ist."""

    __tablename__ = "auftraege_approval_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    approval_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_approvals.id", ondelete="CASCADE"), index=True, nullable=False
    )
    order_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("auftraege_files.id", ondelete="SET NULL"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class ShippingMethod(TenantScoped, Base):
    """Versandart zum Auswählen (seit 0.89), z. B. „Päckchen M“. `tracking_url` mit `{nummer}`;
    `pickup`: Der Kunde holt ab, es gibt kein Paket."""

    __tablename__ = "auftraege_shipping_methods"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    carrier: Mapped[str | None] = mapped_column(String(40))
    dimensions: Mapped[str | None] = mapped_column(String(80))
    max_weight: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))  # kg
    price: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))  # übliches Porto
    liability: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))  # Haftung in €, 0 = keine
    tracking_url: Mapped[str | None] = mapped_column(String(300))
    pickup: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # seit 0.90: Versandart von Sendcloud, das Label lässt sich dort kaufen
    option_code: Mapped[str | None] = mapped_column(String(300))
    contract_id: Mapped[int | None] = mapped_column(BigInteger)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CarrierAccount(TenantScoped, Base):
    """Zugang zu Sendcloud (seit 0.90, höchstens einer); der geheime Schlüssel verschlüsselt."""

    __tablename__ = "auftraege_carrier_accounts"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_auftraege_carrier_accounts_tenant"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    public_key: Mapped[str] = mapped_column(String(100), nullable=False)
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Shipment(TenantScoped, Base):
    """Paket zu einem Lieferschein (seit 0.89). Name und Dienst der Versandart als Kopie; das
    Label (PDF) ist nur intern. Porto nur zur Übersicht, gebucht wird es über den Beleg."""

    __tablename__ = "auftraege_shipments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_documents.id", ondelete="CASCADE"), index=True, nullable=False
    )
    method_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("auftraege_shipping_methods.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    method_name: Mapped[str] = mapped_column(String(80), nullable=False)
    carrier: Mapped[str | None] = mapped_column(String(40))
    pickup: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    shipped_on: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    tracking_number: Mapped[str | None] = mapped_column(String(60), index=True)
    weight: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))  # kg
    cost: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    note: Mapped[str | None] = mapped_column(String(500))
    label_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT")
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # Versandmail
    # Label über Sendcloud (seit 0.90): None = selbst gekauft, pending = Kauf ohne Antwort (dort
    # nachsehen, nie noch einmal kaufen), bought, cancelling = Storno angefragt, cancelled
    label_state: Mapped[str | None] = mapped_column(String(20))
    external_id: Mapped[str | None] = mapped_column(String(100))  # Sendung bei Sendcloud
    parcel_id: Mapped[int | None] = mapped_column(BigInteger)
    tracking_url: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OrderTextBlock(TenantScoped, Base):
    """Textbaustein für Einleitung, Schluss oder Positionen."""

    __tablename__ = "auftraege_texts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_auftraege_texts_name"),
        CheckConstraint(f"kind IN {_in(TEXT_KINDS)}", name="ck_auftraege_texts_kind"),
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
    "party_id": "Kunde",
    "contact_id": "Ansprechpartner",
    "delivery_address": "Lieferanschrift",
    "order_date": "Auftragsdatum",
    "delivery_date": "Liefertermin",
    "customer_reference": "Bestellnummer des Kunden",
    "subject": "Betreff",
    "intro": "Einleitung",
    "closing": "Schlusstext",
    "discount_percent": "Rabatt %",
    "total_gross": "Summe brutto",
    "notes": "Notizen",
    "folder": "Ordner",
    "invoiced_at": "Abgerechnet",
    "sent_at": "Versendet",
    "name": "Bezeichnung",
    "text": "Text",
    "kind": "Art",
    "archived_at": "Archiviert",
}

audited(
    CarrierAccount,
    AuditSpec(
        action="auftraege.carrier_account",
        noun="Sendcloud-Zugang",
        entity_type="auftraege.carrier_account",
        label=lambda a: "",
        labels={"public_key": "Öffentlicher Schlüssel"},
        exclude=frozenset({"secret_encrypted"}),
    ),
)
audited(
    Order,
    AuditSpec(
        action="auftraege.order",
        noun="Auftrag",
        label=lambda o: o.number or "Entwurf",
        entity_type="auftraege.order",
        labels=LABELS,
        exclude=frozenset(
            {
                "total_net",
                "total_vat",
                "small_business",
                "created_by",
                "confirmed_at",
                "done_at",
                "cancelled_at",
                "rest",
                "quote_id",
                "quote_number",
            }
        ),
    ),
)
audited(
    OrderTextBlock,
    AuditSpec(
        action="auftraege.text",
        noun="Textbaustein",
        label=lambda t: t.name,
        entity_type="auftraege.text",
        labels=LABELS,
    ),
)
