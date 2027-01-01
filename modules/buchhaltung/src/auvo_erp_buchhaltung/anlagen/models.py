"""Datenmodell Anlagenverzeichnis (§ 4 Abs. 3 Satz 5 EStG). Die Abschreibung wird nicht
gespeichert, sondern jedes Mal gerechnet (`calc`)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import Boolean, Date, DateTime, Integer, Numeric, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from . import calc


class FixedAsset(TenantScoped, Base):
    __tablename__ = "bh_assets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    group: Mapped[str] = mapped_column("asset_group", String(20), nullable=False)
    acquired_on: Mapped[date] = mapped_column(Date, nullable=False)
    # aus dem Privatvermögen eingelegt; `cost` ist dann der Einlagewert
    contributed: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )
    cost: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    life_years: Mapped[int | None] = mapped_column(Integer)
    opening_year: Mapped[int | None] = mapped_column(Integer)
    opening_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    special: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)
    disposed_on: Mapped[date | None] = mapped_column(Date)
    disposal: Mapped[str | None] = mapped_column(String(20))  # sold | scrapped | withdrawn
    # Eingangsrechnung (optionales Modul, deshalb ohne Fremdschlüssel)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    supplier: Mapped[str | None] = mapped_column(String(200))
    serial_number: Mapped[str | None] = mapped_column(String(100))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    def calc(self) -> calc.Asset:
        return calc.Asset(
            group=self.group,  # type: ignore[arg-type]
            acquired_on=self.acquired_on,
            cost=self.cost,
            method=self.method,  # type: ignore[arg-type]
            life_years=self.life_years,
            opening_year=self.opening_year,
            opening_value=self.opening_value,
            special={int(y): Decimal(v) for y, v in (self.special or {}).items()},
            disposed_on=self.disposed_on,
        )


audited(
    FixedAsset,
    AuditSpec(
        action="buchhaltung.asset",
        noun="Anlagegut",
        label=lambda a: a.name,
        entity_type="buchhaltung.asset",
        labels={
            "name": "Bezeichnung",
            "group": "Gruppe",
            "acquired_on": "Angeschafft am",
            "contributed": "Aus Privatvermögen eingelegt",
            "cost": "Anschaffungskosten",
            "method": "Abschreibung",
            "life_years": "Nutzungsdauer",
            "opening_year": "Übernahme zum 1.1.",
            "opening_value": "Buchwert bei Übernahme",
            "special": "Sonderabschreibung",
            "disposed_on": "Abgang am",
            "disposal": "Art des Abgangs",
            "invoice_id": "Eingangsrechnung",
            "supplier": "Lieferant",
            "serial_number": "Seriennummer",
            "note": "Notiz",
        },
    ),
)
