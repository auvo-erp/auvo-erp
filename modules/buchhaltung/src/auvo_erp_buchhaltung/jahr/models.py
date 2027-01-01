"""Datenmodell Jahresabschluss-Check: selbst abgehakte Punkte und Eingaben der Rechner."""

import uuid
from datetime import datetime

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

# Punkte, die AuVo nicht selbst erkennt
KEYS = {
    "zehn_tage": "Zahlungen um den Jahreswechsel",
    "fahrten": "Fahrten nachgetragen",
    "raeume": "Räume zu Hause",
    "telefon": "Telefon und Internet",
    "privat_bezahlt": "Privat bezahlte Betriebsausgaben",
    "entnahmen": "Private Entnahmen",
}


class YearItem(TenantScoped, Base):
    __tablename__ = "bh_year_items"
    __table_args__ = (UniqueConstraint("tenant_id", "year", "key", name="uq_bh_year_items_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    key: Mapped[str] = mapped_column(String(20), nullable=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Eingaben des Rechners; das Ergebnis steht als Jahreswert in der EÜR
    data: Mapped[dict | None] = mapped_column(JSONB)


audited(
    YearItem,
    AuditSpec(
        action="buchhaltung.year_item",
        noun="Punkt im Jahresabschluss",
        label=lambda i: f"{i.year} {KEYS.get(i.key, i.key)}",
        entity_type="buchhaltung.year_item",
        labels={"year": "Jahr", "key": "Punkt", "done_at": "Erledigt", "data": "Eingaben"},
    ),
)
