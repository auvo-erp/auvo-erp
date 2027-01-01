"""Datenmodell Lager.

Der Bestand wird nicht gespeichert, sondern aus den Bewegungen summiert (`lager_movements`,
nur anfügbar: die Laufzeitrolle darf dort weder ändern noch löschen). Artikel stehen im Modul
Artikel und werden nur über ihre ID angesprochen (kein Fremdschlüssel auf Tabellen anderer
Module); Belege halten Nummer und Bezeichnung als Kopie fest.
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

MOVEMENT_KINDS = ("receipt", "issue", "correction", "inventory")
# Gründe für Umbuchungen von Hand (Bewegungsart „correction“, seit 0.6): Eigenverbrauch,
# Bruch/Schwund, Muster, Korrektur, Sonstiges
REASON_KINDS = ("own_use", "loss", "sample", "correction", "other")
RECEIPT_STATUS = ("draft", "booked", "cancelled")
INVENTORY_STATUS = ("open", "closed")


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _check(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class LagerStockItem(TenantScoped, Base):
    """Lagerangaben eines Artikels oder einer Variante. Fehlt die Zeile, gilt: geführt, ohne
    Mindestbestand und Lagerplatz."""

    __tablename__ = "lager_stock_items"
    __table_args__ = (UniqueConstraint("tenant_id", "item_id", name="uq_lager_stock_items_item"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # False: Bestand wird nicht geführt (z. B. Fertigung auf Bestellung), nicht in Inventur,
    # Nachbestellen und Lagerwert
    tracked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    min_stock: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    bin: Mapped[str | None] = mapped_column(String(60))  # Lagerplatz, frei
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class LagerMovement(TenantScoped, Base):
    """Lagerbewegung: Menge mit Vorzeichen (Zugang positiv). Unveränderbar; Fehler werden mit
    einer Gegenbuchung berichtigt."""

    __tablename__ = "lager_movements"
    __table_args__ = (
        CheckConstraint(_check("kind", MOVEMENT_KINDS), name="ck_lager_movements_kind"),
        CheckConstraint("quantity <> 0", name="ck_lager_movements_quantity"),
        CheckConstraint(
            f"reason_kind IS NULL OR {_check('reason_kind', REASON_KINDS)}",
            name="ck_lager_movements_reason_kind",
        ),
        CheckConstraint(
            "kind <> 'correction' OR reason_kind IS NOT NULL",
            name="ck_lager_movements_correction_reason",
        ),
        UniqueConstraint("reverses_id", name="uq_lager_movements_reverses"),
        Index("ix_lager_movements_item", "tenant_id", "item_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    movement_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    # Grund einer Umbuchung von Hand (REASON_KINDS, seit 0.6); Pflicht bei „correction“
    reason_kind: Mapped[str | None] = mapped_column(String(20))
    # Storno: Bewegung, die diese Gegenbuchung aufhebt (je Bewegung höchstens ein Storno)
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("lager_movements.id", ondelete="RESTRICT")
    )
    # Herkunft, z. B. "lager.receipt" mit der ID des Wareneingangs
    source: Mapped[str | None] = mapped_column(String(40))
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    source_label: Mapped[str | None] = mapped_column(String(60))  # z. B. "WE202600001"
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _now()


class LagerReceipt(TenantScoped, Base):
    """Wareneingang: Entwurf → gebucht (Zugänge) → storniert (Gegenbuchungen). Die Nummer
    kommt beim Buchen."""

    __tablename__ = "lager_receipts"
    __table_args__ = (
        CheckConstraint(_check("status", RECEIPT_STATUS), name="ck_lager_receipts_status"),
        UniqueConstraint("tenant_id", "number", name="uq_lager_receipts_number"),
        Index("ix_lager_receipts_invoice", "invoice_id"),
        Index("ix_lager_receipts_purchase", "purchase_order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", server_default="draft"
    )
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT")
    )
    receipt_date: Mapped[date] = mapped_column(Date, nullable=False)
    delivery_note: Mapped[str | None] = mapped_column(String(60))  # Lieferscheinnr. Lieferant
    note: Mapped[str | None] = mapped_column(Text)
    # verknüpfte Eingangsrechnung (seit 0.3, ohne Fremdschlüssel), Belegnummer als Kopie;
    # auch nach dem Buchen änderbar (ändert keinen Bestand)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    invoice_number: Mapped[str | None] = mapped_column(String(40))
    # Bestellung beim Lieferanten (seit 0.72, ohne Fremdschlüssel), Nummer als Kopie
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    purchase_order_number: Mapped[str | None] = mapped_column(String(40))
    # Scan des Lieferscheins (Dateiablage des Kerns)
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("files.id", ondelete="RESTRICT"))
    file_name: Mapped[str | None] = mapped_column(String(200))
    file_sha256: Mapped[str | None] = mapped_column(String(64))
    booked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    booked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    lines: Mapped[list["LagerReceiptLine"]] = relationship(
        back_populates="receipt",
        cascade="all, delete-orphan",
        order_by="LagerReceiptLine.position",
        lazy="selectin",
    )


class LagerReceiptLine(TenantScoped, Base):
    __tablename__ = "lager_receipt_lines"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_lager_receipt_lines_quantity"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    receipt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("lager_receipts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    item_number: Mapped[str] = mapped_column(String(40), nullable=False)
    item_name: Mapped[str] = mapped_column(String(400), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)

    receipt: Mapped[LagerReceipt] = relationship(back_populates="lines")


class LagerInventory(TenantScoped, Base):
    """Inventur: alle geführten Artikel oder eine Warengruppe. Beim Start wird der Sollbestand
    festgehalten; der Abschluss bucht die Differenz zwischen Gezähltem und dem Bestand zu
    diesem Zeitpunkt. Je Mandant ist höchstens eine Inventur offen."""

    __tablename__ = "lager_inventories"
    __table_args__ = (
        CheckConstraint(_check("status", INVENTORY_STATUS), name="ck_lager_inventories_status"),
        Index(
            "uq_lager_inventories_open",
            "tenant_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", server_default="open"
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    category_name: Mapped[str | None] = mapped_column(String(200))  # Kopie, None = alle
    count_date: Mapped[date] = mapped_column(Date, nullable=False)  # Stichtag
    note: Mapped[str | None] = mapped_column(Text)
    started_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    started_at: Mapped[datetime] = _now()
    closed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    lines: Mapped[list["LagerInventoryLine"]] = relationship(
        back_populates="inventory",
        cascade="all, delete-orphan",
        order_by="LagerInventoryLine.position",
        lazy="selectin",
    )


class LagerInventoryLine(TenantScoped, Base):
    __tablename__ = "lager_inventory_lines"
    __table_args__ = (
        UniqueConstraint("inventory_id", "item_id", name="uq_lager_inventory_lines_item"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    inventory_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("lager_inventories.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    item_number: Mapped[str] = mapped_column(String(40), nullable=False)
    item_name: Mapped[str] = mapped_column(String(400), nullable=False)
    bin: Mapped[str | None] = mapped_column(String(60))
    expected: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)  # Soll beim Start
    counted: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    counted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    counted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # beim Abschluss gebuchte Differenz (0, wenn sie schon stimmte)
    booked: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))

    inventory: Mapped[LagerInventory] = relationship(back_populates="lines")


class LagerOrder(TenantScoped, Base):
    """Stand eines Auftrags (Modul Aufträge, ohne Fremdschlüssel) im Lager. `issued_at`: Ware
    ist ausgebucht (erster Lieferschein oder Abschluss); danach gleicht jede Änderung die
    Differenz ab. `exempt`: Auftrag hat einen Lieferschein, den das Lager nicht mitbekommen
    hat (von vor Lager 0.2 oder bei abgeschaltetem Lager), und wird nie ausgebucht
    (entschieden 11.12.2026)."""

    __tablename__ = "lager_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_id", name="uq_lager_orders_order"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    order_number: Mapped[str | None] = mapped_column(String(40))
    exempt: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


audited(
    LagerStockItem,
    AuditSpec(
        action="lager.item",
        noun="Lagerangaben",
        label=lambda s: str(s.item_id),
        entity=lambda s: ("artikel.item", s.item_id),
        entity_type="artikel.item",
        labels={
            "tracked": "Bestand geführt",
            "min_stock": "Mindestbestand",
            "bin": "Lagerplatz",
            "note": "Notiz",
        },
        exclude=frozenset({"item_id"}),
    ),
)
audited(
    LagerReceipt,
    AuditSpec(
        action="lager.receipt",
        noun="Wareneingang",
        label=lambda r: r.number or "Entwurf",
        entity_type="lager.receipt",
        labels={
            "status": "Status",
            "number": "Nummer",
            "party_id": "Lieferant",
            "receipt_date": "Eingangsdatum",
            "delivery_note": "Lieferschein",
            "note": "Notiz",
            "file_name": "Scan",
            "cancel_reason": "Stornogrund",
            "invoice_number": "Eingangsrechnung",
            "purchase_order_number": "Bestellung",
        },
        exclude=frozenset(
            {
                "file_id",
                "file_sha256",
                "booked_by",
                "cancelled_by",
                "created_by",
                "booked_at",
                "invoice_id",
                "purchase_order_id",
            }
        ),
    ),
)
audited(
    LagerInventory,
    AuditSpec(
        action="lager.inventory",
        noun="Inventur",
        label=lambda i: f"{i.count_date:%d.%m.%Y} {i.category_name or 'alle Artikel'}",
        entity_type="lager.inventory",
        labels={"status": "Status", "note": "Notiz", "count_date": "Stichtag"},
        exclude=frozenset({"started_by", "closed_by", "category_id"}),
    ),
)
