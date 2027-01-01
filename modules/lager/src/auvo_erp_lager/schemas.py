"""Pydantic-Schemas der Lager-API (Fehlertexte auf Deutsch)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Quantity = Annotated[Decimal, Field(max_digits=12, decimal_places=3)]
StockFilter = Literal["all", "below", "negative", "untracked"]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Bestand ----------


class StockRow(BaseModel):
    item_id: uuid.UUID
    number: str
    name: str
    parent_id: uuid.UUID | None
    category_id: uuid.UUID | None
    unit: str
    archived: bool
    tracked: bool
    stock: Decimal
    reserved: Decimal = Decimal(0)  # offene Aufträge (seit 0.2)
    available: Decimal = Decimal(0)  # Bestand − reserviert
    min_stock: Decimal | None
    bin: str | None
    purchase_price_net: Decimal | None
    value: Decimal | None  # Bestand × Einkaufspreis, nur bei positivem Bestand mit Preis


class StockList(BaseModel):
    total: int
    items: list[StockRow]


class Summary(BaseModel):
    tracked_count: int
    below_count: int
    negative_count: int
    value: Decimal  # Lagerwert zu Einkaufspreisen netto
    without_price: int  # Artikel mit Bestand, aber ohne Einkaufspreis


class Category(BaseModel):
    id: uuid.UUID
    name: str


class SettingsIn(BaseModel):
    tracked: bool = True
    min_stock: Quantity | None = Field(default=None, ge=0)
    bin: str | None = Field(default=None, max_length=60)
    note: str | None = Field(default=None, max_length=2000)


class MovementOut(Out):
    id: uuid.UUID
    item_id: uuid.UUID
    quantity: Decimal
    kind: str
    movement_date: date
    reason: str | None
    reason_kind: str | None = None
    reverses_id: uuid.UUID | None = None
    source: str | None
    source_id: uuid.UUID | None
    source_label: str | None
    created_at: datetime


class MovementList(BaseModel):
    total: int
    items: list[MovementOut]


class VariantStock(BaseModel):
    item_id: uuid.UUID
    number: str
    name: str
    variant_label: str | None
    tracked: bool
    stock: Decimal
    reserved: Decimal = Decimal(0)
    available: Decimal = Decimal(0)
    min_stock: Decimal | None
    bin: str | None


class ReservationOut(BaseModel):
    """Reservierung durch einen offenen Auftrag (Modul Aufträge) oder seit 0.48 einen Vorgang
    eines anderen Moduls (z. B. Produktionsauftrag)."""

    order_id: uuid.UUID
    number: str | None
    delivery_date: date | None
    item_id: uuid.UUID
    quantity: Decimal
    kind: str = "Auftrag"
    link: str | None = None


class ItemStock(BaseModel):
    """Karte „Lager“ auf der Artikelseite."""

    item_id: uuid.UUID
    kind: Literal["service", "variants", "single"]
    unit: str
    tracked: bool
    stock: Decimal
    reserved: Decimal = Decimal(0)
    available: Decimal = Decimal(0)
    min_stock: Decimal | None
    bin: str | None
    note: str | None
    variants: list[VariantStock]
    movements: list[MovementOut]
    reservations: list[ReservationOut] = Field(default_factory=list)
    orders_installed: bool = False  # Modul Aufträge aktiv (Spalte „reserviert“ zeigen)


# Grund einer Umbuchung: Eigenverbrauch, Bruch/Schwund, Muster, Korrektur, Sonstiges (seit 0.6)
ReasonKind = Literal["own_use", "loss", "sample", "correction", "other"]


class CorrectionIn(BaseModel):
    quantity: Quantity
    reason_kind: ReasonKind = "correction"
    # Notiz; Pflicht bei „Sonstiges“
    reason: str | None = Field(default=None, max_length=500)
    movement_date: date | None = None


class NewCorrection(CorrectionIn):
    """Umbuchung aus der Liste „Umbuchungen“ (Artikel im Körper)."""

    item_id: uuid.UUID


class CorrectionRow(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    parent_id: uuid.UUID | None  # Grundartikel einer Variante (für den Link)
    number: str | None
    name: str | None
    unit: str | None
    quantity: Decimal
    movement_date: date
    reason_kind: str
    reason: str | None
    created_by_name: str | None
    created_at: datetime
    # Storno einer anderen Umbuchung bzw. schon storniert
    reverses_id: uuid.UUID | None
    reversed: bool


class CorrectionList(BaseModel):
    total: int
    items: list[CorrectionRow]


class CorrectionOut(BaseModel):
    movement: MovementOut
    stock: Decimal
    warnings: list[str]


# ---------- Wareneingang ----------


class ReceiptLineIn(BaseModel):
    item_id: uuid.UUID
    quantity: Quantity
    note: str | None = Field(default=None, max_length=500)


class ReceiptIn(BaseModel):
    party_id: uuid.UUID | None = None
    receipt_date: date
    delivery_note: str | None = Field(default=None, max_length=60)
    note: str | None = Field(default=None, max_length=2000)
    invoice_id: uuid.UUID | None = None  # verknüpfte Eingangsrechnung (seit 0.3)
    lines: list[ReceiptLineIn] = Field(default_factory=list, max_length=500)


class InvoiceLinkIn(BaseModel):
    """Eingangsrechnung verknüpfen (auch nach dem Buchen) oder lösen (`null`)."""

    invoice_id: uuid.UUID | None


class ReceiptLineOut(Out):
    id: uuid.UUID
    position: int
    item_id: uuid.UUID
    item_number: str
    item_name: str
    quantity: Decimal
    note: str | None


class ReceiptOut(Out):
    id: uuid.UUID
    number: str | None
    status: str
    party_id: uuid.UUID | None
    party_name: str | None = None
    receipt_date: date
    delivery_note: str | None
    note: str | None
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = None
    purchase_order_id: uuid.UUID | None = None  # Bestellung (seit 0.72)
    purchase_order_number: str | None = None
    file_name: str | None
    booked_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    created_at: datetime
    lines: list[ReceiptLineOut]
    warnings: list[str] = []
    # Abweichungen zur verknüpften Rechnung (mehr als berechnet, nicht in der Rechnung)
    invoice_hints: list[str] = []
    invoices_enabled: bool = False  # Modul Eingangsrechnungen aktiv


class ReceiptListItem(BaseModel):
    id: uuid.UUID
    number: str | None
    status: str
    party_id: uuid.UUID | None
    party_name: str | None
    receipt_date: date
    delivery_note: str | None
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = None
    purchase_order_id: uuid.UUID | None = None
    purchase_order_number: str | None = None
    line_count: int
    quantity: Decimal
    has_file: bool


class ReceiptList(BaseModel):
    total: int
    items: list[ReceiptListItem]


class InvoiceChoice(BaseModel):
    """Gebuchte Rechnung eines Lieferanten zur Auswahl im Wareneingang."""

    id: uuid.UUID
    number: str | None
    supplier_number: str | None
    invoice_date: date | None
    total_gross: Decimal


class InvoiceStockLine(BaseModel):
    item_id: uuid.UUID
    item_number: str
    item_name: str
    invoiced: Decimal
    received: Decimal
    open: Decimal


class InvoiceReceipt(BaseModel):
    id: uuid.UUID
    number: str | None
    status: str
    receipt_date: date
    delivery_note: str | None


class InvoiceStock(BaseModel):
    """Karte „Lager“ an einer Eingangsrechnung: berechnet, eingegangen, offen je Artikel."""

    invoice_id: uuid.UUID
    number: str | None
    party_id: uuid.UUID | None
    linkable: bool  # gebuchte Rechnung (keine Gutschrift, nicht storniert)
    lines: list[InvoiceStockLine]
    hints: list[str]
    receipts: list[InvoiceReceipt]  # verknüpfte (auch Entwürfe und stornierte)


class CancelIn(BaseModel):
    reason: str = Field(max_length=500)


# ---------- Inventur ----------


class InventoryStart(BaseModel):
    category_id: uuid.UUID | None = None
    count_date: date | None = None
    note: str | None = Field(default=None, max_length=2000)


class CountIn(BaseModel):
    counted: Quantity | None


class InventoryLineOut(Out):
    id: uuid.UUID
    position: int
    item_id: uuid.UUID
    item_number: str
    item_name: str
    bin: str | None
    expected: Decimal
    counted: Decimal | None
    booked: Decimal | None


class InventoryOut(Out):
    id: uuid.UUID
    status: str
    category_id: uuid.UUID | None
    category_name: str | None
    count_date: date
    note: str | None
    started_at: datetime
    closed_at: datetime | None
    lines: list[InventoryLineOut]


class InventoryListItem(BaseModel):
    id: uuid.UUID
    status: str
    category_name: str | None
    count_date: date
    started_at: datetime
    closed_at: datetime | None
    line_count: int
    counted_count: int
    booked_count: int


class InventoryClosed(BaseModel):
    inventory: InventoryOut
    booked: int
    not_counted: int


# ---------- Nachbestellen ----------


class SupplierOffer(BaseModel):
    party_id: uuid.UUID
    party_name: str
    supplier_number: str | None
    last_price_net: Decimal | None
    last_price_date: date | None


class ReorderRow(BaseModel):
    item_id: uuid.UUID
    number: str
    name: str
    unit: str
    stock: Decimal
    reserved: Decimal = Decimal(0)
    available: Decimal = Decimal(0)
    min_stock: Decimal
    on_order: Decimal = Decimal(0)  # bestellt oder im Entwurf, noch nicht da (seit 0.72)
    missing: Decimal  # bis zum Mindestbestand, ohne schon Bestelltes
    suppliers: list[SupplierOffer]


# ---------- Dashboard ----------


class RecentReceipt(BaseModel):
    id: uuid.UUID
    number: str | None
    party_name: str | None
    receipt_date: date
    line_count: int


class Dashboard(BaseModel):
    summary: Summary
    below: list[StockRow]
    receipts: list[RecentReceipt]


# ---------- Aufträge (seit 0.2) ----------


class OrderStockLine(BaseModel):
    item_id: uuid.UUID
    number: str
    name: str
    unit: str
    quantity: Decimal  # Menge im Auftrag
    tracked: bool
    stock: Decimal
    available: Decimal  # Bestand − Reservierungen anderer Aufträge
    issued: Decimal  # für diesen Auftrag ausgebucht


class OrderStock(BaseModel):
    """Karte „Lager“ auf der Auftragsseite."""

    order_id: uuid.UUID
    # partial: Teil geliefert und ausgebucht, der Rest reserviert (seit 0.84)
    state: Literal["reserved", "partial", "issued", "exempt", "none"]
    issued_at: datetime | None
    lines: list[OrderStockLine]
