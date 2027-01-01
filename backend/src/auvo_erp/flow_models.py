"""Tabelle der ausgeblendeten offenen Enden („Passt so“, seit 0.78)."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .tenants.models import TenantScoped


class HiddenOpenEnd(TenantScoped, Base):
    """Ein Beleg, der bei dieser Regel nicht mehr erscheint, für alle Benutzer. Ohne
    Fremdschlüssel: Die Belege gehören den Modulen."""

    __tablename__ = "hidden_open_ends"
    __table_args__ = (UniqueConstraint("tenant_id", "rule", "doc_id", name="uq_hidden_open_ends"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rule: Mapped[str] = mapped_column(String(100), nullable=False)
    doc_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
