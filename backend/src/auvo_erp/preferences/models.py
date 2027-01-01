"""Tabelle der persönlichen Einstellungen."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class UserPreference(Base):
    """Eine Einstellung eines Benutzers in einem Mandanten (RLS), z. B. `nav.favorites`.

    Nur Darstellung, keine Fachdaten: kein Audit-Log. Erlaubte Schlüssel und ihre Form stehen
    in `PREFERENCES` (`api.py`).
    """

    __tablename__ = "user_preferences"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"),
        primary_key=True,
        server_default=text("auvo_current_tenant()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
