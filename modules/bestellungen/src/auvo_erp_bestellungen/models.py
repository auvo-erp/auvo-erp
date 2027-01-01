"""Datenmodell Bestellungen: Bestellung bei einem Lieferanten mit Positionen.

Ablauf: Entwurf → bestellt (Nummer) → teilweise geliefert → geliefert; dazu storniert. Der Stand
nach dem Bestellen ergibt sich aus den gelieferten Mengen (`service.refresh_status`), außer die
Bestellung wurde von Hand abgeschlossen (`closed_at`, der Rest kommt nicht mehr).

Artikelangaben sind Kopien; `item_id` und `sales_order_id` verweisen ohne Fremdschlüssel auf die
Module Artikel und Aufträge.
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
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

STATUSES = ("draft", "ordered", "partial", "received", "cancelled")
CHANNELS = ("webshop", "mail", "other")


def _in(values) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class PurchaseOrder(TenantScoped, Base):
    __tablename__ = "bestellungen_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_bestellungen_orders_number"),
        CheckConstraint(f"status IN {_in(STATUSES)}", name="ck_bestellungen_orders_status"),
        CheckConstraint(f"channel IN {_in(CHANNELS)}", name="ck_bestellungen_orders_channel"),
        Index("ix_bestellungen_orders_tenant_status", "tenant_id", "status"),
        Index("ix_bestellungen_orders_party", "party_id"),
    )

    id: Mapped[uuid.UUID] = _uuid()
    number: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", server_default="draft"
    )
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Wie bestellt wurde; leer im Entwurf
    channel: Mapped[str | None] = mapped_column(String(20))
    # Bestell- oder Auftragsnummer beim Lieferanten
    supplier_reference: Mapped[str | None] = mapped_column(String(60))
    expected_date: Mapped[date | None] = mapped_column(Date)
    show_prices: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    message: Mapped[str | None] = mapped_column(Text)  # Hinweis an den Lieferanten (PDF)
    notes: Mapped[str | None] = mapped_column(Text)  # intern
    total_net: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal(0), server_default=text("0")
    )
    # Fassung: steigt, wenn eine schon abgeschickte Bestellung wieder geöffnet wird
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("files.id", ondelete="RESTRICT"))
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)  # zum Abschließen oder Stornieren
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    lines: Mapped[list["PurchaseOrderLine"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="PurchaseOrderLine.position",
        lazy="selectin",
    )


class PurchaseOrderLine(TenantScoped, Base):
    __tablename__ = "bestellungen_lines"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_bestellungen_lines_quantity"),
        CheckConstraint("price_net >= 0", name="ck_bestellungen_lines_price"),
        CheckConstraint(
            "received_stock >= 0 AND received_manual >= 0", name="ck_bestellungen_lines_received"
        ),
        Index("ix_bestellungen_lines_order", "order_id"),
        Index("ix_bestellungen_lines_item", "item_id"),
        Index("ix_bestellungen_lines_sales_order", "sales_order_id"),
    )

    id: Mapped[uuid.UUID] = _uuid()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bestellungen_orders.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_number: Mapped[str | None] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(400), nullable=False)
    supplier_number: Mapped[str | None] = mapped_column(String(60))
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(3), nullable=False)
    price_net: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    note: Mapped[str | None] = mapped_column(Text)
    # Auftrag, für den die Ware ist (Modul Aufträge), Nummer als Kopie
    sales_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    sales_order_number: Mapped[str | None] = mapped_column(String(40))
    # geliefert laut gebuchten Wareneingängen bzw. von Hand (ohne Lager, freie Positionen)
    received_stock: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, default=Decimal(0), server_default=text("0")
    )
    received_manual: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, default=Decimal(0), server_default=text("0")
    )

    order: Mapped[PurchaseOrder] = relationship(back_populates="lines")

    @property
    def received(self) -> Decimal:
        return self.received_stock + self.received_manual

    @property
    def open(self) -> Decimal:
        return max(self.quantity - self.received, Decimal(0))


class InvoiceLink(TenantScoped, Base):
    """Eingangsrechnung oder Gutschrift zu einer Bestellung (n:m, z. B. Teillieferungen).
    `invoice_id` verweist ohne Fremdschlüssel auf das Modul Eingangsrechnungen."""

    __tablename__ = "bestellungen_invoices"
    __table_args__ = (
        UniqueConstraint("order_id", "invoice_id", name="uq_bestellungen_invoices"),
        Index("ix_bestellungen_invoices_invoice", "invoice_id"),
    )

    id: Mapped[uuid.UUID] = _uuid()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bestellungen_orders.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


class InvoiceLineChoice(TenantScoped, Base):
    """Von Hand gewählte Zuordnung einer Rechnungsposition; ohne `order_line_id` zählt sie als
    Nebenkosten. Gilt nur, solange die Position noch so heißt (Entwürfe ändern sich)."""

    __tablename__ = "bestellungen_invoice_lines"
    __table_args__ = (
        UniqueConstraint("invoice_id", "position", name="uq_bestellungen_invoice_lines"),
    )

    id: Mapped[uuid.UUID] = _uuid()
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    order_line_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bestellungen_lines.id", ondelete="CASCADE")
    )


audited(
    PurchaseOrder,
    AuditSpec(
        action="bestellungen.order",
        noun="Bestellung",
        label=lambda o: o.number or "Entwurf",
        entity_type="bestellungen.order",
        labels={
            "number": "Nummer",
            "status": "Status",
            "party_id": "Lieferant",
            "contact_id": "Ansprechpartner",
            "order_date": "Bestelldatum",
            "channel": "Bestellt über",
            "supplier_reference": "Nummer beim Lieferanten",
            "expected_date": "Liefertermin",
            "show_prices": "Preise auf der Bestellung",
            "message": "Hinweis an den Lieferanten",
            "notes": "Notizen",
            "total_net": "Summe netto",
            "reason": "Grund",
            "sent_at": "Versendet",
        },
        exclude=frozenset(
            {"revision", "file_id", "ordered_at", "closed_at", "cancelled_at", "created_by"}
        ),
    ),
)
