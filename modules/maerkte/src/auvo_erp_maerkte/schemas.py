"""Ein- und Ausgaben der REST-API."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True)]
MAX_DAYS = 31


class AccountIn(BaseModel):
    client_id: Annotated[Text, Field(min_length=1, max_length=100)]
    key: Annotated[Text, Field(min_length=1, max_length=5000)]


class AccountOut(BaseModel):
    connected: bool
    client_id: str | None = None
    # Rechte, die dem Schlüssel fehlen; nur nach einer Prüfung
    missing: list[str] | None = None


class MarketIn(BaseModel):
    name: Annotated[Text, Field(min_length=1, max_length=120)]
    location: Annotated[Text, Field(max_length=200)] | None = None
    date_from: date
    date_to: date
    booth_fee: Decimal | None = Field(None, ge=0, max_digits=10, decimal_places=2)
    note: Annotated[Text, Field(max_length=5000)] | None = None

    @model_validator(mode="after")
    def _days(self):
        days = (self.date_to - self.date_from).days
        if days < 0:
            raise ValueError("Der letzte Tag liegt vor dem ersten")
        if days >= MAX_DAYS:
            raise ValueError(f"Ein Markt dauert höchstens {MAX_DAYS} Tage")
        return self


class Totals(BaseModel):
    count: int = 0  # Verkäufe ohne Erstattungen
    refunds: int = 0
    amount: Decimal = Decimal("0.00")
    cash: Decimal = Decimal("0.00")
    card: Decimal = Decimal("0.00")
    other: Decimal = Decimal("0.00")


class DayTotals(Totals):
    day: date


class MarketOut(BaseModel):
    id: uuid.UUID
    name: str
    location: str | None
    date_from: date
    date_to: date
    booth_fee: Decimal | None
    note: str | None
    fetched_at: datetime | None
    totals: Totals
    open_lines: int


class LineOut(BaseModel):
    id: uuid.UUID
    name: str
    comment: str | None
    quantity: Decimal
    amount: Decimal
    assignment: Literal["open", "item", "none", "deposit"]
    item_id: uuid.UUID | None
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = None
    stock_booked: bool = False
    item_number: str | None = None
    item_name: str | None = None
    same_open: int = 0  # weitere offene Zeilen desselben Produkts der App


class SaleOut(BaseModel):
    id: uuid.UUID
    number: int | None
    sold_at: datetime
    day: date
    amount: Decimal
    cash: Decimal
    card: Decimal
    other: Decimal
    refund: bool
    lines: list[LineOut]


class MarketDetail(MarketOut):
    days: list[DayTotals]
    sales: list[SaleOut]


class AssortmentIn(BaseModel):
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    price: Decimal | None = Field(None, ge=0, max_digits=10, decimal_places=2)
    packed: bool = False


class AssortmentOut(BaseModel):
    item_id: uuid.UUID
    number: str
    name: str
    unit: str
    quantity: Decimal
    price: Decimal | None  # eigener Marktpreis
    item_price: Decimal
    packed: bool
    archived: bool
    stock: Decimal | None  # None: Lager nicht aktiv oder Bestand nicht geführt
    sold: Decimal
    # in der App: noch nicht, wie hier, inzwischen geändert
    app: Literal["missing", "current", "changed"]
    # Variante: Grundartikel und warum sie in der App ein eigenes Produkt ist (sonst None)
    parent_id: uuid.UUID | None
    parent_name: str | None
    variant_label: str | None
    single: str | None


class QuantityIn(BaseModel):
    item_id: uuid.UUID
    quantity: Decimal | None = Field(gt=0, max_digits=12, decimal_places=3)  # None: nicht dabei


class QuantitiesIn(BaseModel):
    items: list[QuantityIn] = Field(min_length=1, max_length=500)


class VariantHit(BaseModel):
    id: uuid.UUID
    number: str
    label: str
    price_gross: Decimal
    stock: Decimal | None  # None: Lager nicht aktiv oder Bestand nicht geführt


class LeftoverOut(BaseModel):
    """Früher einzeln übertragene Variante, die jetzt in einem gemeinsamen Produkt steckt."""

    number: str
    name: str


class CopyIn(BaseModel):
    market_id: uuid.UUID


class CopyOut(BaseModel):
    added: int


class PushOut(BaseModel):
    created: int
    updated: int
    unchanged: int


class FetchOut(BaseModel):
    added: int
    warning: str | None = None  # z. B. Gebühren nicht abrufbar


class InvoiceHit(BaseModel):
    id: uuid.UUID
    number: str | None
    kind: str
    party_name: str
    order_number: str | None
    open_amount: Decimal


Amount = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]


class ClosingIn(BaseModel):
    opening: Amount = Decimal("0.00")
    paid_in: Amount = Decimal("0.00")
    paid_out: Amount = Decimal("0.00")
    counted: Amount
    note: Annotated[Text, Field(max_length=2000)] | None = None


class ClosingOut(BaseModel):
    opening: Decimal
    cash_sales: Decimal
    paid_in: Decimal
    paid_out: Decimal
    counted: Decimal
    note: str | None
    expected: Decimal
    difference: Decimal


class ClosingDay(BaseModel):
    day: date
    cash_sales: Decimal  # laut App, aktuell
    saved: ClosingOut | None


class StockState(BaseModel):
    active: bool
    pending: int  # Zeilen, die noch abzubuchen sind
    booked: int


class MarketResult(BaseModel):
    small_business: bool
    revenue: Decimal
    deposits: Decimal  # bei Rechnungen eingetragen, nicht im Umsatz
    goods: Decimal
    fees: Decimal
    booth_fee: Decimal
    profit: Decimal
    fees_missing: int
    without_item: int
    without_price: int


class ClosingView(BaseModel):
    days: list[ClosingDay]
    stock: StockState
    result: MarketResult


class AssignIn(BaseModel):
    assignment: Literal["open", "item", "none", "deposit"]
    item_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    same: bool = False  # auch für die anderen offenen Zeilen desselben Produkts

    @model_validator(mode="after")
    def _item(self):
        if (self.assignment == "item") != (self.item_id is not None):
            raise ValueError("Bitte einen Artikel wählen")
        if (self.assignment == "deposit") != (self.invoice_id is not None):
            raise ValueError("Bitte eine Rechnung wählen")
        if self.assignment == "deposit" and self.same:
            raise ValueError("Anzahlungen bitte einzeln zuordnen")
        return self


class AssignOut(BaseModel):
    changed: int


class ItemHit(BaseModel):
    id: uuid.UUID
    number: str
    name: str
    price_gross: Decimal
    has_variants: bool = False  # Grundartikel: erst die Varianten wählen
