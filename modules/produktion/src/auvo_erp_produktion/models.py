"""Datenmodell Produktion: Stücklisten, Produktionsaufträge, Fertigmeldungen.

Artikel-IDs sind Kopien (Momentaufnahmen mit Nummer, Name, Einheit); verweisen nur über die
`public`-Schnittstellen von Artikel und Lager gelesen/gebucht wird — nie über fremde Tabellen.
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
from sqlalchemy.orm import Mapped, mapped_column

LINE_KINDS = ("material", "labor")
ORDER_STATUSES = ("planned", "running", "done", "cancelled")


def _qty(name: str, default: str = "0") -> Mapped[Decimal]:
    return mapped_column(Numeric(14, 4), server_default=text(f"'{default}'"), nullable=False)


def _ts(name: str, default: bool = False) -> Mapped[datetime]:
    if default:
        return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    return mapped_column(DateTime(timezone=True))


class Recipe(TenantScoped, Base):
    """Stückliste (Rezept) zu einem Endprodukt-Artikel."""

    __tablename__ = "produktion_rezepte"
    __table_args__ = (UniqueConstraint("tenant_id", "item_id", name="uq_produktion_rezepte_item"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    item_number: Mapped[str] = mapped_column(String(40), nullable=False)
    item_name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit: Mapped[str] = mapped_column(String(3), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts("created_at", True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class RecipeLine(TenantScoped, Base):
    """Position einer Stückliste: Rohmaterial (mit Verschnitt) oder Arbeitszeit."""

    __tablename__ = "produktion_rezeptzeilen"
    __table_args__ = (
        CheckConstraint("kind IN ('material', 'labor')", name="ck_produktion_rezept_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    recipe_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("produktion_rezepte.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_number: Mapped[str | None] = mapped_column(String(40))
    item_name: Mapped[str | None] = mapped_column(String(200))
    unit: Mapped[str | None] = mapped_column(String(3))
    # Menge je Endprodukt-Stück; bei Arbeitszeit: Stunden je Stück
    quantity_per_unit: Mapped[Decimal] = _qty("quantity_per_unit")
    # Mehrverbrauch in Prozent (nur Material): Bedarf = Menge × (1 + Satz/100)
    waste_percent: Mapped[Decimal] = mapped_column(
        Numeric(7, 3), server_default=text("'0'"), nullable=False
    )


class ProductionOrder(TenantScoped, Base):
    """Produktionsauftrag: Endprodukt-Menge aus einer Stückliste, mit Kostenstand."""

    __tablename__ = "produktion_auftraege"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_produktion_auftraege_number"),
        CheckConstraint(
            "status IN ('planned', 'running', 'done', 'cancelled')",
            name="ck_produktion_status",
        ),
        Index("ix_produktion_auftraege_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str] = mapped_column(String(20), nullable=False)
    recipe_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("produktion_rezepte.id", ondelete="SET NULL")
    )
    product_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    product_number: Mapped[str] = mapped_column(String(40), nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit: Mapped[str] = mapped_column(String(3), nullable=False)
    quantity: Mapped[Decimal] = _qty("quantity")
    completed_quantity: Mapped[Decimal] = _qty("completed_quantity")
    status: Mapped[str] = mapped_column(
        String(10), server_default=text("'planned'"), nullable=False
    )
    start_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    # optionaler Bezug zu einem Kundenauftrag (Modul Aufträge, nur ID ohne Fremdschlüssel)
    external_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(Text)
    # Kalkulation (Momentaufnahme, siehe kalkulation.py)
    material_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    labor_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    overhead_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    total_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    cost_per_unit: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    sell_price_net: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    margin_per_unit: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    labor_hours: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts("created_at", True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ProductionOrderLine(TenantScoped, Base):
    """Bedarfszeile eines Produktionsauftrags (aus der Stückliste kopiert)."""

    __tablename__ = "produktion_auftragszeilen"
    __table_args__ = (
        CheckConstraint("kind IN ('material', 'labor')", name="ck_produktion_zeile_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("produktion_auftraege.id", ondelete="CASCADE"), nullable=False
    )
    recipe_line_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("produktion_rezeptzeilen.id", ondelete="SET NULL")
    )
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_number: Mapped[str | None] = mapped_column(String(40))
    item_name: Mapped[str | None] = mapped_column(String(200))
    unit: Mapped[str | None] = mapped_column(String(3))
    quantity_per_unit: Mapped[Decimal] = _qty("quantity_per_unit")
    waste_percent: Mapped[Decimal] = mapped_column(
        Numeric(7, 3), server_default=text("'0'"), nullable=False
    )
    # Bedarf für die ganze Auftragsmenge: Material inkl. Verschnitt, Arbeit in Stunden
    required_quantity: Mapped[Decimal] = _qty("required_quantity")
    # Preis je Einheit (Material: EK netto; Arbeit: Stundensatz), Momentaufnahme
    unit_price_net: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))


class Completion(TenantScoped, Base):
    """Fertigmeldung zu einem Produktionsauftrag (Teilmenge möglich)."""

    __tablename__ = "produktion_fertigmeldungen"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_produktion_fertig_menge"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("produktion_auftraege.id", ondelete="CASCADE"), nullable=False
    )
    quantity: Mapped[Decimal] = _qty("quantity")
    completion_date: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _ts("created_at", True)


class CompletionLine(TenantScoped, Base):
    """Ist-Menge einer Fertigmeldung zu einer Auftragszeile."""

    __tablename__ = "produktion_fertigzeilen"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    completion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("produktion_fertigmeldungen.id", ondelete="CASCADE"), nullable=False
    )
    order_line_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("produktion_auftragszeilen.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_number: Mapped[str | None] = mapped_column(String(40))
    item_name: Mapped[str | None] = mapped_column(String(200))
    unit: Mapped[str | None] = mapped_column(String(3))
    actual_quantity: Mapped[Decimal] = _qty("actual_quantity")


audited(
    Recipe,
    AuditSpec(
        action="produktion.recipe",
        noun="Stückliste",
        label=lambda r: r.item_name,
        entity_type="produktion.recipe",
        exclude=frozenset({"item_id"}),
    ),
)
audited(
    ProductionOrder,
    AuditSpec(
        action="produktion.order",
        noun="Produktionsauftrag",
        label=lambda o: o.number,
        entity_type="produktion.order",
        exclude=frozenset({"material_cost", "labor_cost", "overhead_cost", "total_cost"}),
    ),
)
