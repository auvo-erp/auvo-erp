"""Datenmodell Aufgaben."""

import uuid
from datetime import date, datetime, time

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

REPEATS = ("daily", "weekly", "monthly", "yearly")
ENTITY = "aufgaben.task"


class Task(TenantScoped, Base):
    __tablename__ = "aufgaben_tasks"
    __table_args__ = (
        CheckConstraint(
            "repeat IN ('daily', 'weekly', 'monthly', 'yearly')", name="ck_aufgaben_tasks_repeat"
        ),
        CheckConstraint(
            "due IS NOT NULL OR (repeat IS NULL AND due_time IS NULL)",
            name="ck_aufgaben_tasks_due",
        ),
        CheckConstraint("(ref_type IS NULL) = (ref_id IS NULL)", name="ck_aufgaben_tasks_ref"),
        Index(
            "ix_aufgaben_tasks_open", "tenant_id", "due", postgresql_where=text("done_at IS NULL")
        ),
        Index("ix_aufgaben_tasks_ref", "tenant_id", "ref_type", "ref_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    due: Mapped[date | None] = mapped_column(Date)
    due_time: Mapped[time | None] = mapped_column(Time)
    important: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    repeat: Mapped[str | None] = mapped_column(String(10))
    # Termin im Rhythmus der Wiederholung; bleibt beim Verschieben stehen
    planned: Mapped[date | None] = mapped_column(Date)
    # Tag im Monat der ersten Fälligkeit: Der 31. wird im Februar zum 28., im März wieder zum 31.
    repeat_day: Mapped[int | None] = mapped_column(Integer)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL"), index=True
    )
    # Bezug auf Beleg oder Mail eines anderen Moduls (kein Fremdschlüssel), siehe refs.py
    ref_type: Mapped[str | None] = mapped_column(String(50))
    ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ref_label: Mapped[str | None] = mapped_column(String(200))
    # von selbst angelegt zum Nachfassen eines Angebots
    followup: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # gesetzt, wenn sich die Aufgabe von selbst erledigt hat, z. B. „Angebot angenommen“
    done_reason: Mapped[str | None] = mapped_column(String(100))
    # nächster Termin einer wiederkehrenden Aufgabe, entsteht beim Erledigen
    next_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("aufgaben_tasks.id", ondelete="SET NULL")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


audited(
    Task,
    AuditSpec(
        action=ENTITY,
        noun="Aufgabe",
        label=lambda t: t.title,
        entity_type=ENTITY,
        labels={
            "title": "Titel",
            "note": "Notiz",
            "due": "Fällig",
            "due_time": "Uhrzeit",
            "important": "Wichtig",
            "repeat": "Wiederholung",
            "party_id": "Kunde oder Lieferant",
            "ref_label": "Bezug",
            "done_at": "Erledigt",
            "done_reason": "Von selbst erledigt",
        },
        exclude=frozenset(
            {
                "planned",
                "repeat_day",
                "ref_type",
                "ref_id",
                "followup",
                "next_id",
                "created_by",
                "updated_at",
            }
        ),
    ),
)
