"""Datenmodell Shop: Verbindungen, Artikel-Zuordnungen, Kunden und Bestellungen.

Das ERP führt die Artikel: Name, Beschreibung, Preis, EAN und Bestand
gehen vom ERP in den Shop. Aus dem Shop kommen Bestellungen (und mit ihnen Kunden).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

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
from sqlalchemy.orm import Mapped, mapped_column

SECRET_PURPOSE = "shop-api-key"
SYSTEMS = ("shopware", "prestashop", "shopify")
# Bestellung im ERP: übernommen (Auftrag angelegt), wartet auf Klärung, übersprungen
ORDER_STATES = ("imported", "review", "skipped")


def _now():
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ShopConnection(TenantScoped, Base):
    """Ein angebundener Shop (Zugangsdaten nur verschlüsselt)."""

    __tablename__ = "shop_connections"
    __table_args__ = (
        CheckConstraint("system IN ('shopware', 'prestashop', 'shopify')", name="ck_shop_system"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    system: Mapped[str] = mapped_column(String(20), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    # Shopware: Zugangsschlüssel einer Integration (client_id) + Geheimschlüssel (secret)
    # PrestaShop: Webservice-Schlüssel (secret); Shopify: Admin-API-Token (secret)
    username: Mapped[str | None] = mapped_column(String(254))
    client_id: Mapped[str | None] = mapped_column(String(254))
    secret_encrypted: Mapped[str] = mapped_column(Text, server_default=text("''"), nullable=False)
    secret2_encrypted: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    # Verkaufskanal für neue Artikel (Shopware)
    sales_channel_id: Mapped[str | None] = mapped_column(String(64))
    # Bestellungen ab diesem Tag; Stand des letzten Abrufs (geänderte seitdem)
    orders_since: Mapped[date | None] = mapped_column(Date)
    orders_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    last_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Startkategorie des Verkaufskanals, unter der das ERP die Kategorien führt (None: noch
    # nie abgeglichen; der erste Abgleich übernimmt den Baum aus dem Shop)
    category_root_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ShopCategory(TenantScoped, Base):
    """Kategorie im Shop, im ERP geführt (Baum unter der Startkategorie des Verkaufskanals).

    Ohne `external_id`: im ERP angelegt, der nächste Abgleich legt sie an. `managed` falsch:
    später im Shop angelegt, nur angezeigt (übernehmen oder löschen). `deleted_at`: im ERP
    gelöscht, der nächste Abgleich löscht sie im Shop und dann hier."""

    __tablename__ = "shop_categories"
    __table_args__ = (
        Index(
            "uq_shop_categories_ext",
            "tenant_id",
            "connection_id",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shop_connections.id", ondelete="CASCADE"), index=True, nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("shop_categories.id", ondelete="CASCADE"), index=True
    )
    external_id: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    managed: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class ShopProductCategory(TenantScoped, Base):
    """Shop-Produkt (Grundartikel) in einer Kategorie; Varianten erben im Shop."""

    __tablename__ = "shop_product_categories"

    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shop_products.id", ondelete="CASCADE"), primary_key=True
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shop_categories.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class ShopProduct(TenantScoped, Base):
    """Artikel ↔ Shop-Produkt. Nur `item_id`: im ERP für den Shop freigegeben, wird beim
    nächsten Abgleich angelegt. Nur `external_id`: Produkt im Shop ohne ERP-Artikel (zuordnen
    oder übernehmen). Beides: verknüpft, das ERP schreibt Änderungen in den Shop."""

    __tablename__ = "shop_products"
    __table_args__ = (
        Index(
            "uq_shop_products_ext",
            "tenant_id",
            "connection_id",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
        Index(
            "uq_shop_products_item",
            "tenant_id",
            "connection_id",
            "item_id",
            unique=True,
            postgresql_where=text("item_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shop_connections.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # Artikel/Variante
    external_id: Mapped[str | None] = mapped_column(String(254))
    external_parent_id: Mapped[str | None] = mapped_column(String(254))
    is_variant: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    sku: Mapped[str | None] = mapped_column(String(254))
    name: Mapped[str | None] = mapped_column(String(400))
    # zuletzt in den Shop geschrieben: Prüfsumme der Artikeldaten und Bestand
    pushed_hash: Mapped[str | None] = mapped_column(String(64))
    pushed_stock: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    # Kategorien aus dem Shop noch zu übernehmen (Produkt im Shop vorgefunden); danach führt
    # das ERP auch die Kategorien des Produkts
    adopt_categories: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ShopCustomer(TenantScoped, Base):
    """Shop-Kunde (auch Gast) ↔ Kunde im ERP."""

    __tablename__ = "shop_customers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "connection_id", "external_id", name="uq_shop_customers_ext"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shop_connections.id", ondelete="CASCADE"), index=True, nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(254), nullable=False)
    party_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = _now()


class ShopOrder(TenantScoped, Base):
    """Bestellung aus dem Shop und was das ERP daraus gemacht hat. `data` hält die gelesene
    Bestellung nur, solange sie auf Klärung wartet (danach geleert)."""

    __tablename__ = "shop_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "connection_id", "external_id", name="uq_shop_orders_ext"),
        CheckConstraint("state IN ('imported', 'review', 'skipped')", name="ck_shop_orders_state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shop_connections.id", ondelete="CASCADE"), index=True, nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(254), nullable=False)
    number: Mapped[str | None] = mapped_column(String(100))
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customer_name: Mapped[str | None] = mapped_column(String(300))
    total_gross: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    shop_state: Mapped[str | None] = mapped_column(String(50))
    payment_state: Mapped[str | None] = mapped_column(String(50))
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # Auftrag im ERP
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status_pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


audited(
    ShopConnection,
    AuditSpec(
        action="shop.connection",
        noun="Shop-Verbindung",
        entity_type="shop.connection",
        label=lambda c: c.name,
        labels={
            "name": "Name",
            "system": "System",
            "base_url": "Adresse",
            "client_id": "Zugangsschlüssel",
            "enabled": "Aktiv",
            "sales_channel_id": "Verkaufskanal",
            "orders_since": "Bestellungen ab",
        },
        exclude=frozenset(
            {
                "secret_encrypted",
                "secret2_encrypted",
                "last_sync_at",
                "last_error",
                "last_result",
                "orders_watermark",
                "username",
            }
        ),
    ),
)
