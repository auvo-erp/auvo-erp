"""Mandanten und mandantenbezogene Nummernkreise.

Jede Tabelle mit Mandantenbezug erbt von `TenantScoped`. Die Spalte `tenant_id` wird
von der Datenbank selbst gefüllt (`auvo_current_tenant()`, gesetzt je Transaktion) und
per Row-Level Security geprüft. Die Policies stehen in den Migrationen.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base

SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]*$"


class Tenant(Base):
    """Mandant. Bewusst ohne RLS: Anmeldung und Mandantenwechsel müssen ihn lesen können."""

    __tablename__ = "tenants"
    __table_args__ = (CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="ck_tenants_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TenantScoped:
    """Mixin für Tabellen mit Mandantenbezug (RLS-Policy in der Migration anlegen!)."""

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"),
        server_default=text("auvo_current_tenant()"),
        nullable=False,
    )


class NumberRange(TenantScoped, Base):
    """Nummernkreis je Mandant, z. B. "party" für Kundennummern.

    Vergabe per `UPDATE … RETURNING`: die Zeilensperre reiht parallele Vergaben ein, ein
    Rollback gibt die Nummer zurück. So bleiben Nummernkreise lückenlos. Das Format (z. B.
    `R{jahr}{nr:05}`) bestimmt die Darstellung; der Zähler läuft über Jahre weiter.
    """

    __tablename__ = "number_ranges"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"),
        server_default=text("auvo_current_tenant()"),
        primary_key=True,
    )
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    next_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    format: Mapped[str] = mapped_column(String(50), nullable=False, server_default="{nr}")
    # Erste Vergabe: danach lässt sich der Startwert nicht mehr ändern (lückenlos)
    last_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
