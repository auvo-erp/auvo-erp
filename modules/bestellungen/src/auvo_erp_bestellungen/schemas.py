"""API-Schemas für Bestellungen. Beträge und Mengen gehen als Text hinaus (Decimal)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field

Status = Literal["draft", "ordered", "partial", "received", "cancelled"]
Channel = Literal["webshop", "mail", "other"]
Unit = Literal["C62", "SET", "PR", "HUR", "DAY", "MTR", "MTK", "KGM", "LTR", "LS"]
Quantity = Annotated[Decimal, Field(gt=0, le=10**8, decimal_places=3)]
Price = Annotated[Decimal, Field(ge=0, le=10**9, decimal_places=4)]


def _clean(v: Any) -> Any:
    if isinstance(v, str):
        return v.strip() or None
    return v


def _text(max_length: int):
    """Freitext; leer wird null."""
    return Annotated[Annotated[str, Field(max_length=max_length)] | None, BeforeValidator(_clean)]


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Eingaben ----------


class LineIn(BaseModel):
    """Position. Fehlen `supplier_number` oder `price_net` ganz, kommen sie aus dem Artikel;
    `null` heißt bewusst leer."""

    item_id: uuid.UUID | None = None
    name: _text(400) = None
    supplier_number: _text(60) = None
    quantity: Quantity
    unit: Unit | None = None
    price_net: Price | None = None
    note: _text(500) = None
    sales_order_id: uuid.UUID | None = None


class OrderCreate(BaseModel):
    party_id: uuid.UUID
    contact_id: uuid.UUID | None = None
    supplier_reference: _text(60) = None
    expected_date: date | None = None
    show_prices: bool | None = None  # leer: Einstellung des Moduls
    message: _text(5000) = None
    notes: _text(5000) = None
    lines: list[LineIn] = Field(default_factory=list, max_length=500)


class OrderPatch(BaseModel):
    """Entwurf: alles. Danach nur Nummer beim Lieferanten, Liefertermin und Notizen.
    `lines` ersetzt alle Positionen."""

    party_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    supplier_reference: _text(60) = None
    expected_date: date | None = None
    show_prices: bool | None = None
    message: _text(5000) = None
    notes: _text(5000) = None
    lines: list[LineIn] | None = Field(None, max_length=500)


class PlaceIn(BaseModel):
    """Als bestellt vermerken (die Bestellung selbst lief im Webshop oder anders)."""

    channel: Literal["webshop", "other"] = "webshop"
    supplier_reference: _text(60) = None
    expected_date: date | None = None


class SendIn(BaseModel):
    to: list[EmailStr] = Field(min_length=1, max_length=10)
    cc: list[EmailStr] = Field(default_factory=list, max_length=10)
    bcc_me: bool = False
    subject: Annotated[str, Field(min_length=1, max_length=200)]
    body: Annotated[str, Field(min_length=1, max_length=20000)]


class ReasonIn(BaseModel):
    reason: _text(1000) = None


class ReceivedIn(BaseModel):
    quantity: Annotated[Decimal, Field(ge=0, le=10**8, decimal_places=3)]


class CollectLine(BaseModel):
    party_id: uuid.UUID
    item_id: uuid.UUID
    quantity: Quantity
    sales_order_id: uuid.UUID | None = None


class CollectIn(BaseModel):
    lines: list[CollectLine] = Field(min_length=1, max_length=500)


class LinkIn(BaseModel):
    receipt_id: uuid.UUID


# ---------- Ausgaben ----------


class LineOut(_Out):
    id: uuid.UUID
    position: int
    item_id: uuid.UUID | None
    item_number: str | None
    name: str
    supplier_number: str | None
    quantity: Decimal
    unit: str
    price_net: Decimal | None
    total_net: Decimal | None = None
    note: str | None
    sales_order_id: uuid.UUID | None
    sales_order_number: str | None
    received: Decimal
    open: Decimal
    # Lieferung läuft über den Wareneingang im Lager; sonst von Hand abhaken
    via_stock: bool = False
    # Nummer gilt für den Grundartikel: Größe/Farbe muss im Webshop gewählt werden
    number_inherited: bool = False


class ReceiptOut(BaseModel):
    id: uuid.UUID
    number: str | None
    status: str
    receipt_date: date
    delivery_note: str | None
    quantity: Decimal


class OrderOut(_Out):
    id: uuid.UUID
    number: str | None
    status: Status
    party_id: uuid.UUID
    party_name: str = ""
    contact_id: uuid.UUID | None
    order_date: date
    channel: Channel | None
    usual_channel: Channel = "webshop"
    supplier_reference: str | None
    expected_date: date | None
    overdue: bool = False
    show_prices: bool
    message: str | None
    notes: str | None
    total_net: Decimal
    revision: int
    has_pdf: bool = False
    ordered_at: datetime | None
    sent_at: datetime | None
    closed_at: datetime | None
    cancelled_at: datetime | None
    reason: str | None
    created_at: datetime
    lines: list[LineOut]
    receipts: list[ReceiptOut] = []
    stock_enabled: bool = False  # Modul Lager aktiv


class OrderListItem(_Out):
    id: uuid.UUID
    number: str | None
    status: Status
    party_id: uuid.UUID
    party_name: str = ""
    order_date: date
    expected_date: date | None
    overdue: bool = False
    supplier_reference: str | None
    total_net: Decimal
    line_count: int = 0
    open_count: int = 0  # Positionen, die noch nicht ganz da sind


class OrderList(BaseModel):
    items: list[OrderListItem]
    total: int
    limit: int
    offset: int


class ItemHit(BaseModel):
    """Treffer der Artikelsuche; mit `variants` > 0 ein Grundartikel (Raster öffnen)."""

    id: uuid.UUID
    number: str
    name: str
    unit: str
    variants: int = 0
    supplier_number: str | None = None
    number_inherited: bool = False
    price_net: Decimal | None = None


class VariantCell(BaseModel):
    id: uuid.UUID
    number: str
    name: str
    unit: str
    options: list[str]  # Ausprägungen in der Reihenfolge von `Variants.axes`
    supplier_number: str | None
    number_inherited: bool
    price_net: Decimal | None
    available: Decimal | None  # None: kein Bestand geführt


class Variants(BaseModel):
    """Varianten eines Grundartikels für das Raster: Achsen mit sortierten Ausprägungen."""

    id: uuid.UUID
    name: str
    axes: list[str]
    values: list[list[str]]
    items: list[VariantCell]


class SupplierChoice(BaseModel):
    party_id: uuid.UUID
    party_name: str
    supplier_number: str | None
    last_price_net: Decimal | None


class NeedReason(BaseModel):
    label: str
    link: str | None = None
    quantity: Decimal


class NeedRow(BaseModel):
    item_id: uuid.UUID
    number: str
    name: str
    unit: str
    stock: Decimal
    reserved: Decimal
    min_stock: Decimal | None
    ordered: Decimal  # bestellt, noch nicht da
    draft: Decimal  # steht schon in einem Entwurf
    missing: Decimal
    reasons: list[NeedReason]
    suppliers: list[SupplierChoice]


class SalesNeedRow(BaseModel):
    item_id: uuid.UUID
    number: str
    name: str
    unit: str
    quantity: Decimal
    available: Decimal | None
    ordered: Decimal
    missing: Decimal
    suppliers: list[SupplierChoice]


class SalesOrderView(BaseModel):
    """Tab „Einkauf“ am Auftrag: was fehlt und welche Bestellungen es dafür gibt."""

    needs: list[SalesNeedRow]
    orders: list[OrderListItem]


class Collected(BaseModel):
    id: uuid.UUID
    number: str | None
    party_name: str
    lines: int


class Dashboard(BaseModel):
    draft_count: int
    open_count: int
    open_net: Decimal
    overdue_count: int
    items: list[OrderListItem]


# ---------- Eingangsrechnungen (seit 0.73) ----------


class OrderLinkIn(BaseModel):
    order_id: uuid.UUID


class LineChoiceIn(BaseModel):
    """Rechnungsposition zuordnen; `null` heißt Nebenkosten."""

    order_line_id: uuid.UUID | None


class HintOut(_Out):
    level: Literal["warn", "info"]
    text: str


class MatchRow(BaseModel):
    """Bestellposition im Abgleich. `here` ist die Menge auf dem betrachteten Beleg."""

    line_id: uuid.UUID
    order_id: uuid.UUID
    order_number: str | None
    name: str
    item_number: str | None
    unit: str
    sales_order_number: str | None
    ordered: Decimal
    received: Decimal
    charged: Decimal
    here: Decimal
    price_net: Decimal | None
    invoice_price_net: Decimal | None
    hints: list[HintOut]


class RestRow(BaseModel):
    """Rechnungsposition ohne Bestellposition: Nebenkosten oder nicht bestellt."""

    position: int
    name: str
    quantity: Decimal
    net: Decimal
    extra: bool
    chosen: bool


class ChosenRow(BaseModel):
    """Von Hand zugeordnete Rechnungsposition (zum Zurücknehmen)."""

    position: int
    name: str


class InvoiceOrder(_Out):
    id: uuid.UUID
    number: str | None
    status: Status
    order_date: date
    supplier_reference: str | None
    total_net: Decimal


class InvoiceView(BaseModel):
    """Tab „Bestellung“ an der Eingangsrechnung."""

    linkable: bool
    orders: list[InvoiceOrder]
    rows: list[MatchRow]
    rest: list[RestRow]
    chosen: list[ChosenRow]
    warnings: int


class OrderChoice(InvoiceOrder):
    reason: str | None  # warum vorgeschlagen


class LinkedInvoice(BaseModel):
    id: uuid.UUID
    number: str | None
    supplier_number: str | None
    kind: str
    status: str
    invoice_date: date | None
    total_net: Decimal


class OrderInvoices(BaseModel):
    """Karte „Rechnungen“ an der Bestellung."""

    invoices: list[LinkedInvoice]
    rows: list[MatchRow]


class CostRow(BaseModel):
    label: str
    source: Literal["invoice", "order", "stock"]
    order_id: uuid.UUID | None = None
    order_number: str | None = None
    quantity: Decimal
    unit: str
    amount: Decimal | None  # None: Preis unbekannt


class Costs(BaseModel):
    """Material eines Auftrags. Kleinunternehmer: alle Beträge brutto, sonst netto."""

    gross: bool
    value: Decimal
    material: Decimal
    extras: Decimal
    total: Decimal
    rest: Decimal
    estimated: bool  # enthält Preise laut Bestellung oder Einkaufspreis
    rows: list[CostRow]
