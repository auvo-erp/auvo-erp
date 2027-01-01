"""Gemerkte Spaltenzuordnung je Importart (seit 0.92). Nur Überschriften, keine Daten."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..tenants.models import TenantScoped


class ImportMapping(TenantScoped, Base):
    __tablename__ = "import_mappings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"), server_default=text("auvo_current_tenant()"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    # Überschrift in Vergleichsform → Angabe, „“ = nicht übernehmen
    columns: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)
    options: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
