"""Tabelle der Dashboards: Layout eines Benutzers oder Vorlage einer Rolle."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..modules.base import MENU_GROUPS
from ..tenants.models import TenantScoped

# Dashboards: Haupt-Dashboard und je Bereich der Navigation eins (seit 0.40)
AREAS = ("main", *MENU_GROUPS)


class Dashboard(TenantScoped, Base):
    """Widgets mit Position, Größe und Einstellungen (`items`, Form in `schemas.py`).

    Genau eins von `user_id` (eigenes Dashboard) und `role_id` (Vorlage der Rolle); `area`:
    Haupt-Dashboard (`main`) oder Bereich der Navigation (seit 0.40).
    """

    __tablename__ = "dashboards"
    __table_args__ = (
        CheckConstraint("(user_id IS NULL) <> (role_id IS NULL)", name="ck_dashboards_owner"),
        CheckConstraint(
            "area IN (" + ", ".join(f"'{a}'" for a in AREAS) + ")", name="ck_dashboards_area"
        ),
        UniqueConstraint("tenant_id", "user_id", "area", name="uq_dashboards_user"),
        UniqueConstraint("tenant_id", "role_id", "area", name="uq_dashboards_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))
    area: Mapped[str] = mapped_column(
        String(20), nullable=False, default="main", server_default="main"
    )
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
