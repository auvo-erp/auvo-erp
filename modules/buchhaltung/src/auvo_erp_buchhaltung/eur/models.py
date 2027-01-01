"""Datenmodell EÜR: Jahreswerte von Hand und Abschlüsse.

Die Auswertung selbst wird nicht gespeichert, sondern jedes Mal aus den Zahlungen der anderen
Module berechnet. Ein Abschluss hält fest, was abgegeben wurde (Zeilen und PDF), damit spätere
Änderungen an Zahlungen oder Konten auffallen.
"""

import uuid
from datetime import datetime
from decimal import Decimal

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column


class EurManualValue(TenantScoped, Base):
    """Jahreswert von Hand (z. B. AfA, Pauschalen, Korrekturen der Gewinnermittlung), Betrag in
    der Richtung des Codes (Ausgaben positiv). Zählt nur, wenn der Zeitraum zwölf Monate hat."""

    __tablename__ = "bh_eur_manual_values"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    # von einem Rechner im Jahresabschluss angelegt (seit 0.69): telefon, werkstatt, buero
    helper: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EurClosing(TenantScoped, Base):
    """Abschluss eines Jahres: Stand der Zeilen beim Abgeben und das PDF (Dateiablage).
    Unveränderbar; ein neuer Abschluss desselben Jahres löst den alten ab."""

    __tablename__ = "bh_eur_closings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    form_year: Mapped[int] = mapped_column(Integer, nullable=False)
    lines: Mapped[dict] = mapped_column(JSONB, nullable=False)  # {"98": ["123.45", "0.00"]}
    profit: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    preliminary: Mapped[bool] = mapped_column(Boolean, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    closed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    closed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


audited(
    EurManualValue,
    AuditSpec(
        action="eur.manual",
        noun="EÜR-Jahreswert",
        label=lambda v: f"{v.year} {v.code}",
        entity_type="eur.manual",
        labels={"year": "Jahr", "code": "EÜR-Code", "amount": "Betrag", "note": "Notiz"},
    ),
)
audited(
    EurClosing,
    AuditSpec(
        action="eur.closing",
        noun="EÜR-Abschluss",
        label=lambda c: str(c.year),
        entity_type="eur.closing",
        labels={"year": "Jahr", "profit": "Gewinn/Verlust", "preliminary": "Vorläufig"},
        exclude=frozenset({"lines"}),
    ),
)
