"""Datenmodell Artikel: Artikel (auch Varianten), Warengruppen, Merkmale, Staffelpreise, Bilder.

Preise sind Bruttopreise mit vier Nachkommastellen. Varianten sind eigene Artikel mit
`parent_id`; Art, Name, Beschreibung, Einheit, Steuersatz, Warengruppe und Einkaufskonto
übernehmen sie vom Grundartikel (beim Speichern des Grundartikels nachgezogen), Nummer, Preis,
EAN und Bilder haben sie selbst.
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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

ITEM_KINDS = ("product", "service")
# Einheiten nach UN/ECE Recommendation 20 (wie in der E-Rechnung)
UNITS = {
    "C62": "Stück",
    "SET": "Set",
    "PR": "Paar",
    "HUR": "Stunde",
    "DAY": "Tag",
    "MTR": "Meter",
    "MTK": "Quadratmeter",
    "KGM": "Kilogramm",
    "LTR": "Liter",
    "LS": "Pauschale",
}
TAX_RATES = (Decimal("0"), Decimal("7"), Decimal("19"))
SURCHARGE_KINDS = ("amount", "percent")


def _in(values) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Category(TenantScoped, Base):
    """Warengruppe (Art „product“) oder Dienstleistungsgruppe („service“, seit 0.9)."""

    __tablename__ = "artikel_categories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "name", name="uq_artikel_categories_name"),
        CheckConstraint(f"kind IN {_in(ITEM_KINDS)}", name="ck_artikel_categories_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default="product", server_default=text("'product'")
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Manufacturer(TenantScoped, Base):
    """Hersteller eines Artikels (seit 0.55), z. B. „Fruit of the Loom“; Liste wie die
    Warengruppen, archivieren statt löschen."""

    __tablename__ = "artikel_manufacturers"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_artikel_manufacturers_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Attribute(TenantScoped, Base):
    """Merkmal für Varianten, z. B. „Größe“ oder „Farbe“."""

    __tablename__ = "artikel_attributes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "name", name="uq_artikel_attributes_name"),
        CheckConstraint(f"kind IN {_in(ITEM_KINDS)}", name="ck_artikel_attributes_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Art der Artikel, für die das Merkmal gilt (seit 0.9)
    kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default="product", server_default=text("'product'")
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    values: Mapped[list["AttributeValue"]] = relationship(
        back_populates="attribute",
        cascade="all, delete-orphan",
        order_by="(AttributeValue.position, AttributeValue.label)",
    )


class AttributeValue(TenantScoped, Base):
    """Ausprägung eines Merkmals, z. B. „XL“; `code` wird an die Variantennummer gehängt."""

    __tablename__ = "artikel_attribute_values"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "attribute_id", "code", name="uq_artikel_attribute_values_code"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    attribute_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("artikel_attributes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    code: Mapped[str] = mapped_column(String(10), nullable=False)
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    attribute: Mapped[Attribute] = relationship(back_populates="values")


class Item(TenantScoped, Timestamps, Base):
    """Artikel: Produkt oder Leistung; mit `parent_id` eine Variante."""

    __tablename__ = "artikel_items"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(ITEM_KINDS)}", name="ck_artikel_items_kind"),
        CheckConstraint(f"unit IN {_in(UNITS)}", name="ck_artikel_items_unit"),
        CheckConstraint("tax_rate IN (0, 7, 19)", name="ck_artikel_items_tax_rate"),
        UniqueConstraint("tenant_id", "number", name="uq_artikel_items_number"),
        UniqueConstraint("tenant_id", "dolibarr_id", name="uq_artikel_items_dolibarr_id"),
        # je Grundartikel jede Kombination nur einmal
        UniqueConstraint("tenant_id", "parent_id", "variant_key", name="uq_artikel_items_variant"),
        Index("ix_artikel_items_tenant_name", "tenant_id", "name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Text für Belege (Angebot, Rechnung)
    description: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(3), server_default=text("'C62'"), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), server_default=text("19"), nullable=False
    )
    price_gross: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), server_default=text("0"), nullable=False
    )
    purchase_price_net: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    # Datum des Einkaufspreises: Beleg, aus dem er stammt, oder Tag der Eingabe von Hand
    purchase_price_date: Mapped[date | None] = mapped_column(Date)
    # Konto für den Einkauf (Modul Buchhaltung, seit 0.4), Kontonummer ohne Fremdschlüssel
    purchase_account: Mapped[str | None] = mapped_column(String(8))
    # Produktionseigenschaften (seit 0.47): Einstufung und Fähigkeiten je Artikel
    is_raw_material: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    is_finished_product: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    can_order: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    can_produce: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    can_sell: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    can_process: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("artikel_categories.id", ondelete="SET NULL"), index=True
    )
    ean: Mapped[str | None] = mapped_column(String(14))
    notes: Mapped[str | None] = mapped_column(Text)
    # Herstellerangaben (seit 0.55); Varianten übernehmen sie vom Grundartikel
    manufacturer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("artikel_manufacturers.id", ondelete="SET NULL"), index=True
    )
    # unverbindliche Preisempfehlung des Herstellers, brutto
    msrp_gross: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    material: Mapped[str | None] = mapped_column(Text)
    print_details: Mapped[str | None] = mapped_column(Text)
    # Werte eigener Felder, Objekt "artikel.item" unter System → Eigene Felder
    custom: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)
    # Artikel-ID aus Dolibarr (Import)
    dolibarr_id: Mapped[int | None] = mapped_column(Integer)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Varianten
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("artikel_items.id", ondelete="CASCADE"), index=True
    )
    # Ausprägungen der Variante; variant_key = sortierte IDs, für die Eindeutigkeit
    variant_value_ids: Mapped[list[uuid.UUID] | None] = mapped_column(ARRAY(UUID(as_uuid=True)))
    variant_key: Mapped[str | None] = mapped_column(String(400))
    variant_label: Mapped[str | None] = mapped_column(String(200))
    # Preis von Hand gesetzt statt aus Grundpreis und Aufpreisen
    price_manual: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )

    tiers: Mapped[list["PriceTier"]] = relationship(
        cascade="all, delete-orphan", order_by="PriceTier.min_qty"
    )
    options: Mapped[list["ItemOption"]] = relationship(cascade="all, delete-orphan")
    images: Mapped[list["ItemImage"]] = relationship(
        cascade="all, delete-orphan", order_by="(ItemImage.position, ItemImage.created_at)"
    )


class PriceTier(TenantScoped, Base):
    """Staffelpreis am Grundartikel: ab `min_qty` gilt `price_gross`."""

    __tablename__ = "artikel_price_tiers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "item_id", "min_qty", name="uq_artikel_price_tiers_qty"),
        CheckConstraint("min_qty > 1", name="ck_artikel_price_tiers_min_qty"),
        CheckConstraint("price_gross >= 0", name="ck_artikel_price_tiers_price"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("artikel_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    min_qty: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    price_gross: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)


class ItemOption(TenantScoped, Base):
    """Ausprägung, aus der für den Grundartikel Varianten erzeugt werden, mit Aufpreis."""

    __tablename__ = "artikel_item_options"
    __table_args__ = (
        UniqueConstraint("tenant_id", "item_id", "value_id", name="uq_artikel_item_options"),
        CheckConstraint(
            f"surcharge_kind IN {_in(SURCHARGE_KINDS)}", name="ck_artikel_item_options_kind"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("artikel_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    value_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("artikel_attribute_values.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    surcharge_kind: Mapped[str] = mapped_column(
        String(10), server_default=text("'amount'"), nullable=False
    )
    # Aufpreis brutto in Euro bzw. in Prozent vom Grundpreis
    surcharge: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), server_default=text("0"), nullable=False
    )

    value: Mapped[AttributeValue] = relationship(lazy="joined")


class ItemImage(TenantScoped, Base):
    """Bild eines Artikels (PNG/JPEG in der Dateiablage des Kerns); das erste ist das Hauptbild."""

    __tablename__ = "artikel_images"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("artikel_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(50), nullable=False)
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SupplierItem(TenantScoped, Timestamps, Base):
    """Artikel bei einem Lieferanten: dessen Artikelnummer und der zuletzt gezahlte Preis.
    Wird beim Buchen von Eingangsrechnungen gelernt oder von Hand gepflegt."""

    __tablename__ = "artikel_supplier_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "item_id", "party_id", name="uq_artikel_supplier_items_item"),
        # je Lieferant gehört eine seiner Artikelnummern zu genau einem Artikel
        UniqueConstraint(
            "tenant_id", "party_id", "supplier_number", name="uq_artikel_supplier_items_number"
        ),
        CheckConstraint("last_price_net >= 0", name="ck_artikel_supplier_items_price"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("artikel_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), index=True, nullable=False
    )
    supplier_number: Mapped[str | None] = mapped_column(String(60))
    # Netto-Einzelpreis je Einheit des Artikels laut letztem Beleg
    last_price_net: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    last_price_date: Mapped[date | None] = mapped_column(Date)


# ---------- Audit-Log ----------

LABELS = {
    "number": "Nummer",
    "kind": "Art",
    "name": "Bezeichnung",
    "description": "Beschreibung",
    "unit": "Einheit",
    "tax_rate": "Steuersatz",
    "price_gross": "Preis brutto",
    "purchase_price_net": "Einkaufspreis netto",
    "purchase_price_date": "Datum Einkaufspreis",
    "purchase_account": "Einkaufskonto",
    "party_id": "Lieferant",
    "supplier_number": "Artikelnummer des Lieferanten",
    "last_price_net": "Letzter Einkaufspreis",
    "last_price_date": "Datum letzter Einkauf",
    "category_id": "Warengruppe",
    "manufacturer_id": "Hersteller",
    "msrp_gross": "UVP brutto",
    "material": "Materialeigenschaften",
    "print_details": "Druckdetails",
    "ean": "EAN",
    "notes": "Notizen",
    "dolibarr_id": "Dolibarr-ID",
    "archived_at": "Archiviert",
    "variant_label": "Variante",
    "price_manual": "Preis von Hand",
    "min_qty": "Ab Menge",
    "surcharge_kind": "Aufpreisart",
    "surcharge": "Aufpreis",
    "label": "Bezeichnung",
    "code": "Kürzel",
    "position": "Reihenfolge",
    "filename": "Datei",
}


def _item_of(obj) -> tuple[str, object]:
    return "artikel.item", obj.item_id


audited(
    Item,
    AuditSpec(
        action="artikel.item",
        noun="Artikel",
        label=lambda i: f"{i.number} {i.name}".strip(),
        entity_type="artikel.item",
        labels=LABELS,
        exclude=frozenset({"parent_id", "variant_value_ids", "variant_key"}),
    ),
)
audited(
    PriceTier,
    AuditSpec(
        action="artikel.tier",
        noun="Staffelpreis",
        label=lambda t: f"ab {t.min_qty}",
        entity=_item_of,
        labels=LABELS,
        exclude=frozenset({"item_id"}),
    ),
)
audited(
    ItemOption,
    AuditSpec(
        action="artikel.option",
        noun="Variantenausprägung",
        label=lambda o: str(o.value_id),
        entity=_item_of,
        labels=LABELS,
        exclude=frozenset({"item_id"}),
    ),
)
audited(
    ItemImage,
    AuditSpec(
        action="artikel.image",
        noun="Artikelbild",
        label=lambda i: i.filename,
        entity=_item_of,
        labels=LABELS,
        exclude=frozenset({"item_id", "file_id"}),
    ),
)
audited(
    Category,
    AuditSpec(
        action="artikel.category",
        noun="Warengruppe",
        label=lambda c: c.name,
        entity_type="artikel.category",
        labels={"name": "Name", "kind": "Art", "archived_at": "Archiviert"},
    ),
)
audited(
    Manufacturer,
    AuditSpec(
        action="artikel.manufacturer",
        noun="Hersteller",
        label=lambda m: m.name,
        entity_type="artikel.manufacturer",
        labels={"name": "Name", "archived_at": "Archiviert"},
    ),
)
audited(
    Attribute,
    AuditSpec(
        action="artikel.attribute",
        noun="Merkmal",
        label=lambda a: a.name,
        entity_type="artikel.attribute",
        labels={
            "name": "Name",
            "kind": "Art",
            "position": "Reihenfolge",
            "archived_at": "Archiviert",
        },
    ),
)
audited(
    AttributeValue,
    AuditSpec(
        action="artikel.value",
        noun="Ausprägung",
        label=lambda v: v.label,
        entity=lambda v: ("artikel.attribute", v.attribute_id),
        labels=LABELS,
        exclude=frozenset({"attribute_id"}),
    ),
)
audited(
    SupplierItem,
    AuditSpec(
        action="artikel.supplier",
        noun="Lieferantenartikel",
        label=lambda s: s.supplier_number or "ohne Nummer",
        entity=_item_of,
        labels=LABELS,
        exclude=frozenset({"item_id"}),
    ),
)
