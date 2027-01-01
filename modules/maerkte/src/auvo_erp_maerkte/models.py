"""Datenmodell Märkte: Zugang zu PayPal POS, Märkte, übernommene Verkäufe."""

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

SECRET_PURPOSE = "maerkte-paypal-pos"
# Zuordnung einer Zeile: offen, Artikel des ERP, ausdrücklich ohne Artikel, Anzahlung
ASSIGNMENTS = ("open", "item", "none", "deposit")
# Produkte der App ohne festen Preis: freie Eingabe und Anzahlung zu einer Bestellung
SPECIALS = {"free": "Sonstiges", "deposit": "Anzahlung"}


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _now():
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PosAccount(TenantScoped, Base):
    """Zugang zu PayPal POS (höchstens einer je Mandant); der Schlüssel nur verschlüsselt."""

    __tablename__ = "maerkte_accounts"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_maerkte_accounts_tenant"),)

    id: Mapped[uuid.UUID] = _id()
    client_id: Mapped[str] = mapped_column(String(100), nullable=False)
    key_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()


class Market(TenantScoped, Base):
    """Ein Markt mit Stand, ein oder mehrere aufeinanderfolgende Tage."""

    __tablename__ = "maerkte_markets"
    __table_args__ = (
        CheckConstraint("date_to >= date_from", name="ck_maerkte_markets_days"),
        CheckConstraint("booth_fee >= 0", name="ck_maerkte_markets_fee"),
    )

    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    location: Mapped[str | None] = mapped_column(String(200))
    date_from: Mapped[date] = mapped_column(Date, nullable=False)
    date_to: Mapped[date] = mapped_column(Date, nullable=False)
    booth_fee: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))  # brutto, wie bezahlt
    note: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class AssortmentItem(TenantScoped, Base):
    """Artikel, der zum Markt mitkommt."""

    __tablename__ = "maerkte_assortment"
    __table_args__ = (
        UniqueConstraint("tenant_id", "market_id", "item_id", name="uq_maerkte_assortment_item"),
        CheckConstraint("quantity > 0", name="ck_maerkte_assortment_quantity"),
        CheckConstraint("price >= 0", name="ck_maerkte_assortment_price"),
    )

    id: Mapped[uuid.UUID] = _id()
    market_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("maerkte_markets.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))  # brutto; leer: Artikelpreis
    packed: Mapped[bool] = mapped_column(Boolean, nullable=False)


class PosProduct(TenantScoped, Base):
    """Produkt, das das ERP in der App angelegt hat: ein Artikel oder ein freier Betrag.

    Die Kennungen vergibt das ERP vor dem ersten Übertragen, damit ein abgebrochener Versuch
    kein zweites Produkt anlegt; ohne `pushed_at` ist es in der App noch nicht bestätigt."""

    __tablename__ = "maerkte_products"
    __table_args__ = (
        UniqueConstraint("tenant_id", "item_id", name="uq_maerkte_products_item"),
        UniqueConstraint("tenant_id", "special", name="uq_maerkte_products_special"),
        UniqueConstraint("tenant_id", "variant_uuid", name="uq_maerkte_products_variant"),
        CheckConstraint("(item_id IS NULL) <> (special IS NULL)", name="ck_maerkte_products_kind"),
    )

    id: Mapped[uuid.UUID] = _id()
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    special: Mapped[str | None] = mapped_column(String(10))
    product_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    variant_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    # zuletzt übertragen: Name, Preis, Steuersatz, Nummer, EAN als Text zum Vergleichen
    pushed: Mapped[str | None] = mapped_column(Text)
    pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PosGroup(TenantScoped, Base):
    """Produkt der App für einen Grundartikel; seine Varianten wählt man dort aus (seit 0.82).
    Die Kennungen vergibt das ERP vorher, wie bei `PosProduct`."""

    __tablename__ = "maerkte_groups"
    __table_args__ = (
        UniqueConstraint("tenant_id", "parent_item_id", name="uq_maerkte_groups_parent"),
    )

    id: Mapped[uuid.UUID] = _id()
    parent_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    product_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    pushed: Mapped[str | None] = mapped_column(Text)  # zuletzt übertragen, zum Vergleichen
    pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PosGroupVariant(TenantScoped, Base):
    """Kennung einer Variante in der App. Bleibt, auch wenn die Variante dort nicht mehr steht:
    Frühere Verkäufe gehören weiter zu ihr."""

    __tablename__ = "maerkte_group_variants"
    __table_args__ = (
        UniqueConstraint("tenant_id", "item_id", name="uq_maerkte_group_variants_item"),
        UniqueConstraint("tenant_id", "variant_uuid", name="uq_maerkte_group_variants_variant"),
    )

    id: Mapped[uuid.UUID] = _id()
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("maerkte_groups.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    variant_uuid: Mapped[str] = mapped_column(String(36), nullable=False)


class Sale(TenantScoped, Base):
    """Verkauf oder Erstattung (Beträge negativ), wie PayPal POS ihn liefert. Unveränderlich,
    nur die Gebühr kommt später dazu."""

    __tablename__ = "maerkte_sales"
    __table_args__ = (
        UniqueConstraint("tenant_id", "external_id", name="uq_maerkte_sales_external"),
    )

    id: Mapped[uuid.UUID] = _id()
    market_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("maerkte_markets.id", ondelete="CASCADE"), index=True, nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    number: Mapped[int | None] = mapped_column(Integer)  # Belegnummer der App
    sold_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    cash: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    card: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    other: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    refund: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Kennungen der Zahlungen, zu denen PayPal die Gebühr nennt (None: noch nicht geholt)
    payment_ids: Mapped[list | None] = mapped_column(JSONB)
    # Gebühr der Kartenzahlung, bei einer Rückgabe negativ; None: noch nicht bekannt
    fee: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    lines: Mapped[list["SaleLine"]] = relationship(
        cascade="all, delete-orphan", order_by="SaleLine.position", passive_deletes=True
    )


class SaleLine(TenantScoped, Base):
    """Zeile eines Verkaufs; nur die Zuordnung zum Artikel ändert sich."""

    __tablename__ = "maerkte_sale_lines"
    __table_args__ = (
        CheckConstraint(
            "assignment IN ('open', 'item', 'none', 'deposit')",
            name="ck_maerkte_sale_lines_assignment",
        ),
        CheckConstraint(
            "(assignment = 'item') = (item_id IS NOT NULL)", name="ck_maerkte_sale_lines_item"
        ),
        CheckConstraint(
            "(assignment = 'deposit') = (payment_id IS NOT NULL AND invoice_id IS NOT NULL)",
            name="ck_maerkte_sale_lines_deposit",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    sale_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("maerkte_sales.id", ondelete="CASCADE"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    sku: Mapped[str | None] = mapped_column(String(100))
    barcode: Mapped[str | None] = mapped_column(String(100))
    variant_uuid: Mapped[str | None] = mapped_column(String(64))
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    # nach Rabatten; die Summe der Zeilen ist der Betrag des Verkaufs
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    assignment: Mapped[str] = mapped_column(String(10), nullable=False)
    # Artikel des Moduls Artikel (kein Fremdschlüssel)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))  # laut App
    # Anzahlung: Rechnung und Zahlung im Modul Rechnungen (kein Fremdschlüssel)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    stock_booked: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )


class Closing(TenantScoped, Base):
    """Kassenabgleich eines Tages: gezähltes Geld gegen das, was in der Kasse sein müsste."""

    __tablename__ = "maerkte_closings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "market_id", "day", name="uq_maerkte_closings_day"),
    )

    id: Mapped[uuid.UUID] = _id()
    market_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("maerkte_markets.id"), index=True, nullable=False
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    opening: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # Wechselgeld
    # Barverkäufe laut App beim Speichern
    cash_sales: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    paid_in: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    paid_out: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    counted: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


audited(
    PosAccount,
    AuditSpec(
        action="maerkte.account",
        noun="PayPal-POS-Zugang",
        entity_type="maerkte.account",
        label=lambda a: "",
        labels={"client_id": "Client-ID"},
        exclude=frozenset({"key_encrypted"}),
    ),
)
audited(
    Market,
    AuditSpec(
        action="maerkte.market",
        noun="Markt",
        entity_type="maerkte.market",
        label=lambda m: m.name,
        labels={
            "name": "Name",
            "location": "Ort",
            "date_from": "Erster Tag",
            "date_to": "Letzter Tag",
            "booth_fee": "Standgebühr",
            "note": "Notiz",
        },
        exclude=frozenset({"fetched_at"}),
    ),
)
audited(
    Closing,
    AuditSpec(
        action="maerkte.closing",
        noun="Kassenabgleich",
        entity_type="maerkte.closing",
        label=lambda c: f"{c.day:%d.%m.%Y}",
        labels={
            "day": "Tag",
            "opening": "Wechselgeld",
            "cash_sales": "Barverkäufe",
            "paid_in": "Einlagen",
            "paid_out": "Entnahmen",
            "counted": "Gezählt",
            "note": "Notiz",
        },
        exclude=frozenset({"market_id", "created_by", "updated_at"}),
    ),
)
