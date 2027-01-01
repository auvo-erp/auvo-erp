"""Datenmodell Zeiten."""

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

ENTITY = "zeiten.entry"
MAX_MINUTES = 24 * 60


class Activity(TenantScoped, Base):
    """Tätigkeit, z. B. „Montage“. Benutzte werden ausgeblendet statt gelöscht."""

    __tablename__ = "zeiten_activities"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_zeiten_activities_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)


class TimeEntry(TenantScoped, Base):
    """Erfasste Zeit; ohne `minutes` läuft die Uhr noch (höchstens eine je Benutzer)."""

    __tablename__ = "zeiten_entries"
    __table_args__ = (
        CheckConstraint(
            f"minutes IS NULL OR minutes BETWEEN 1 AND {MAX_MINUTES}",
            name="ck_zeiten_entries_minutes",
        ),
        CheckConstraint(
            "minutes IS NOT NULL OR started_at IS NOT NULL", name="ck_zeiten_entries_running"
        ),
        Index(
            "uq_zeiten_entries_running",
            "tenant_id",
            "user_id",
            unique=True,
            postgresql_where=text("minutes IS NULL"),
        ),
        Index("ix_zeiten_entries_day", "tenant_id", "day"),
        Index("ix_zeiten_entries_order", "tenant_id", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    # nur mit Stoppuhr oder eingetragener Uhrzeit; das Ende ergibt sich aus der Dauer
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    minutes: Mapped[int | None] = mapped_column(Integer)
    activity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("zeiten_activities.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    note: Mapped[str | None] = mapped_column(Text)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL"), index=True
    )
    # Auftrag des Moduls Aufträge (kein Fremdschlüssel); der Kunde kommt dann vom Auftrag
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Stundensatz beim Erfassen; ohne Wert gilt der aktuelle
    hourly_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class OrderPlan(TenantScoped, Base):
    """Geplante Stunden eines Auftrags."""

    __tablename__ = "zeiten_plans"
    __table_args__ = (
        UniqueConstraint("tenant_id", "order_id", name="uq_zeiten_plans_order"),
        CheckConstraint("minutes > 0", name="ck_zeiten_plans_minutes"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)


audited(
    TimeEntry,
    AuditSpec(
        action=ENTITY,
        noun="Zeit",
        label=lambda e: f"vom {e.day:%d.%m.%Y}",
        entity_type=ENTITY,
        labels={
            "day": "Tag",
            "started_at": "Beginn",
            "minutes": "Minuten",
            "note": "Notiz",
            "party_id": "Kunde",
            "hourly_rate": "Stundensatz",
        },
        exclude=frozenset({"user_id", "activity_id", "order_id", "updated_at"}),
    ),
)
audited(
    Activity,
    AuditSpec(
        action="zeiten.activity",
        noun="Tätigkeit",
        label=lambda a: a.name,
        entity_type="zeiten.activity",
        labels={"name": "Name", "active": "Aktiv"},
        exclude=frozenset({"position"}),
    ),
)
