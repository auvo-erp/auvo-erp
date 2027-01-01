"""API-Schemas für Artikel. Beträge kommen als Zahl oder Text und gehen als Text hinaus
(Decimal, vier Nachkommastellen), damit nichts durch Gleitkomma verfälscht wird."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from .models import UNITS

ItemKind = Literal["product", "service"]
Unit = Literal["C62", "SET", "PR", "HUR", "DAY", "MTR", "MTK", "KGM", "LTR", "LS"]
TaxRate = Literal[0, 7, 19]
SurchargeKind = Literal["amount", "percent"]

assert set(Unit.__args__) == set(UNITS)  # Liste im Modell und hier gleich halten

Money = Annotated[Decimal, Field(ge=0, le=Decimal("9999999999"), decimal_places=4)]
Quantity = Annotated[Decimal, Field(gt=0, le=Decimal("999999999"), decimal_places=3)]


def _clean(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def normalize_ean(v: str | None) -> str | None:
    """GTIN-8, -12, -13 oder -14 mit Prüfziffer."""
    v = _clean(v)
    if v is None:
        return None
    v = v.replace(" ", "")
    if not v.isdigit() or len(v) not in (8, 12, 13, 14):
        raise ValueError("EAN muss 8, 12, 13 oder 14 Ziffern haben")
    digits = [int(c) for c in v]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits[:-1])))
    if (10 - total % 10) % 10 != digits[-1]:
        raise ValueError("Prüfziffer der EAN stimmt nicht")
    return v


Ean = Annotated[str | None, BeforeValidator(normalize_ean)]


def _text(max_length: int):
    """Freitext; leer wird null."""
    # Länge nur am Text prüfen: als Einschränkung der Union scheitert sie an null (Serverfehler)
    return Annotated[Annotated[str, Field(max_length=max_length)] | None, BeforeValidator(_clean)]


# Kontonummer (Modul Buchhaltung); leer wird null
Account = Annotated[Annotated[str, Field(pattern=r"^\d{4,8}$")] | None, BeforeValidator(_clean)]


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Warengruppen und Merkmale ----------


class CategoryIn(_Base):
    name: str = Field(min_length=1, max_length=100)
    # Warengruppe („product“) oder Dienstleistungsgruppe („service“); nicht änderbar
    kind: ItemKind = "product"


class CategoryPatch(_Base):
    name: str | None = Field(None, min_length=1, max_length=100)
    archived: bool | None = None


class CategoryOut(_Out):
    id: uuid.UUID
    kind: ItemKind
    name: str
    archived_at: datetime | None


class ManufacturerIn(_Base):
    name: str = Field(min_length=1, max_length=100)


class ManufacturerPatch(_Base):
    name: str | None = Field(None, min_length=1, max_length=100)
    archived: bool | None = None


class ManufacturerOut(_Out):
    id: uuid.UUID
    name: str
    archived_at: datetime | None


class ValueIn(_Base):
    label: str = Field(min_length=1, max_length=100)
    # Kürzel für die Variantennummer, z. B. "XL" oder "RT"
    code: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9]+$")
    position: int = Field(0, ge=0, le=10000)

    @field_validator("code")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class ValuePatch(_Base):
    label: str | None = Field(None, min_length=1, max_length=100)
    code: str | None = Field(None, min_length=1, max_length=10, pattern=r"^[A-Za-z0-9]+$")
    position: int | None = Field(None, ge=0, le=10000)
    archived: bool | None = None

    @field_validator("code")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class ValueOut(_Out):
    id: uuid.UUID
    attribute_id: uuid.UUID
    label: str
    code: str
    position: int
    archived_at: datetime | None


class AttributeIn(_Base):
    name: str = Field(min_length=1, max_length=100)
    # Art der Artikel, für die das Merkmal gilt; nicht änderbar
    kind: ItemKind = "product"
    position: int = Field(0, ge=0, le=10000)
    values: list[ValueIn] = Field(default_factory=list, max_length=200)


class AttributePatch(_Base):
    name: str | None = Field(None, min_length=1, max_length=100)
    position: int | None = Field(None, ge=0, le=10000)
    archived: bool | None = None


class AttributeOut(_Out):
    id: uuid.UUID
    kind: ItemKind
    name: str
    position: int
    archived_at: datetime | None
    values: list[ValueOut]


# ---------- Artikel ----------


class ItemCreate(_Base):
    # leer: aus dem Nummernkreis "artikel.artikel"
    number: _text(40) = None
    kind: ItemKind = "product"
    name: str = Field(min_length=1, max_length=200)
    description: _text(10000) = None
    unit: Unit = "C62"
    tax_rate: TaxRate = 19
    price_gross: Money = Decimal(0)
    purchase_price_net: Money | None = None
    # Produktionseigenschaften (seit 0.47)
    is_raw_material: bool = False
    is_finished_product: bool = False
    can_order: bool = True
    can_produce: bool = False
    can_sell: bool = True
    can_process: bool = True
    purchase_account: Account = None
    category_id: uuid.UUID | None = None
    ean: Ean = None
    notes: _text(10000) = None
    # Herstellerangaben (seit 0.55)
    manufacturer_id: uuid.UUID | None = None
    msrp_gross: Money | None = None
    material: _text(5000) = None
    print_details: _text(5000) = None
    dolibarr_id: int | None = Field(None, ge=1)
    custom: dict[str, Any] = Field(default_factory=dict)


class ItemPatch(_Base):
    """Bei Varianten nur Nummer, Preis, EAN, Einkaufspreis, Notizen, eigene Felder, Archiv."""

    number: str | None = Field(None, min_length=1, max_length=40)
    kind: ItemKind | None = None
    name: str | None = Field(None, min_length=1, max_length=200)
    description: _text(10000) = None
    unit: Unit | None = None
    tax_rate: TaxRate | None = None
    price_gross: Money | None = None
    # Variante: false setzt den Preis wieder aus Grundpreis und Aufpreisen
    price_manual: bool | None = None
    purchase_price_net: Money | None = None
    purchase_account: Account = None
    is_raw_material: bool | None = None
    is_finished_product: bool | None = None
    can_order: bool | None = None
    can_produce: bool | None = None
    can_sell: bool | None = None
    can_process: bool | None = None
    category_id: uuid.UUID | None = None
    ean: Ean = None
    notes: _text(10000) = None
    manufacturer_id: uuid.UUID | None = None
    msrp_gross: Money | None = None
    material: _text(5000) = None
    print_details: _text(5000) = None
    dolibarr_id: int | None = Field(None, ge=1)
    archived: bool | None = None
    # Je Schlüssel übernommen, null entfernt einen Wert
    custom: dict[str, Any] | None = None


class TierIn(_Base):
    min_qty: Quantity
    price_gross: Money


class TierOut(_Out):
    min_qty: Decimal
    price_gross: Decimal


class OptionIn(_Base):
    value_id: uuid.UUID
    surcharge_kind: SurchargeKind = "amount"
    surcharge: Annotated[Decimal, Field(ge=-100000, le=100000, decimal_places=4)] = Decimal(0)


class OptionOut(_Out):
    value_id: uuid.UUID
    surcharge_kind: str
    surcharge: Decimal


class ImageOut(_Out):
    id: uuid.UUID
    filename: str
    content_type: str
    position: int


class VariantOut(_Out):
    id: uuid.UUID
    number: str
    variant_label: str | None
    variant_value_ids: list[uuid.UUID]
    price_gross: Decimal
    price_manual: bool
    ean: str | None
    archived_at: datetime | None


class ItemListItem(_Out):
    id: uuid.UUID
    number: str
    kind: str
    name: str
    unit: str
    tax_rate: Decimal
    price_gross: Decimal
    category_id: uuid.UUID | None
    parent_id: uuid.UUID | None
    variant_label: str | None
    variant_count: int = 0
    image_id: uuid.UUID | None = None
    archived_at: datetime | None


class ItemList(BaseModel):
    items: list[ItemListItem]
    total: int
    limit: int
    offset: int


class ItemOut(_Out):
    id: uuid.UUID
    number: str
    kind: str
    name: str
    description: str | None
    unit: str
    tax_rate: Decimal
    price_gross: Decimal
    purchase_price_net: Decimal | None
    purchase_price_date: date | None
    purchase_account: str | None = None
    # Produktionseigenschaften (seit 0.47)
    is_raw_material: bool = False
    is_finished_product: bool = False
    can_order: bool = True
    can_produce: bool = False
    can_sell: bool = True
    can_process: bool = True
    category_id: uuid.UUID | None
    ean: str | None
    notes: str | None
    manufacturer_id: uuid.UUID | None = None
    msrp_gross: Decimal | None = None
    material: str | None = None
    print_details: str | None = None
    custom: dict
    dolibarr_id: int | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    parent_id: uuid.UUID | None
    parent_number: str | None = None
    variant_label: str | None
    variant_value_ids: list[uuid.UUID] | None
    price_manual: bool
    tiers: list[TierOut]
    options: list[OptionOut]
    images: list[ImageOut]
    variants: list[VariantOut] = Field(default_factory=list)


class SupplierItemIn(_Base):
    party_id: uuid.UUID
    supplier_number: _text(60) = None


class SupplierItemPatch(_Base):
    supplier_number: _text(60) = None


class SupplierItemOut(_Out):
    id: uuid.UUID
    party_id: uuid.UUID
    party_number: str = ""
    party_name: str = ""
    supplier_number: str | None
    last_price_net: Decimal | None
    last_price_date: date | None


class GenerateResult(BaseModel):
    created: int
    existing: int


class PriceOut(BaseModel):
    item_id: uuid.UUID
    quantity: Decimal
    unit_price_gross: Decimal
    tax_rate: Decimal


class AccountHit(BaseModel):
    number: str
    label: str
    group: str | None
    hidden: bool
