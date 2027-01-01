"""Datenmodell Fahrtenliste: betriebliche Fahrten mit dem privaten Auto (seit 0.67)."""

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
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

# Pauschale je gefahrenem Kilometer mit dem Pkw (§ 5 Abs. 2 BRKG, § 9 Abs. 1 Satz 3 Nr. 4a EStG)
RATE = Decimal("0.30")


class Trip(TenantScoped, Base):
    __tablename__ = "bh_trips"
    __table_args__ = (CheckConstraint("distance > 0", name="ck_bh_trips_distance"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    day: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    destination: Mapped[str] = mapped_column(String(200), nullable=False)
    purpose: Mapped[str] = mapped_column(String(300), nullable=False)
    # Kilometer wie eingegeben: einfache Strecke mit Rückweg oder die ganze Fahrt
    distance: Mapped[Decimal] = mapped_column(Numeric(6, 1), nullable=False)
    round_trip: Mapped[bool] = mapped_column(Boolean, nullable=False)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    @property
    def km(self) -> Decimal:
        return self.distance * 2 if self.round_trip else self.distance

    @property
    def amount(self) -> Decimal:
        """Eine Nachkommastelle mal 0,30 € ist immer ein ganzer Centbetrag."""
        return (self.km * RATE).quantize(Decimal("0.01"))


audited(
    Trip,
    AuditSpec(
        action="buchhaltung.trip",
        noun="Fahrt",
        label=lambda t: f"{t.day:%d.%m.%Y} {t.destination}",
        entity_type="buchhaltung.trip",
        labels={
            "day": "Datum",
            "destination": "Ziel",
            "purpose": "Zweck",
            "distance": "Kilometer",
            "round_trip": "Hin und zurück",
            "party_id": "Kunde oder Lieferant",
        },
        exclude=frozenset({"created_by", "updated_at"}),
    ),
)
