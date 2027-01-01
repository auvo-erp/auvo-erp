"""Tabellen der Modulverwaltung: aktiv je Mandant, installiert je Server."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ARRAY, Boolean, DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class TenantModule(Base):
    """Ob ein installiertes Modul in einem Mandanten aktiv ist (RLS je Mandant).

    Ohne Zeile ist ein Modul nicht aktiv. Deaktivieren lässt die Daten des Moduls stehen.
    """

    __tablename__ = "tenant_modules"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"),
        primary_key=True,
        server_default=text("auvo_current_tenant()"),
    )
    module_id: Mapped[str] = mapped_column(String(41), primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    changed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class ModuleSetting(Base):
    """Einstellungen eines Moduls je Mandant (RLS). Geheimnisse verschlüsselt in `values`."""

    __tablename__ = "module_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"),
        primary_key=True,
        server_default=text("auvo_current_tenant()"),
    )
    module_id: Mapped[str] = mapped_column(String(41), primary_key=True)
    values: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class ModuleInstall(Base):
    """Module, die auf diesem Server installiert sind oder waren (ohne Mandantenbezug).

    Pflegt `auvo-erp migrate`. Beim Deinstallieren merkt sich `revisions` den Stand des
    Migrationszweigs, damit eine spätere Neuinstallation dort weitermacht.
    """

    __tablename__ = "module_installs"

    module_id: Mapped[str] = mapped_column(String(41), primary_key=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    installed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revisions: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), server_default=text("'{}'"), nullable=False
    )
    # ersetzt durch dieses Modul (seit 0.36); der Umzug ist dann erledigt
    replaced_by: Mapped[str | None] = mapped_column(String(41))


class ModuleJob(Base):
    """Letzter Lauf einer Hintergrundaufgabe eines Moduls je Mandant (RLS, seit 0.29).

    Fällig ist eine Aufgabe, wenn seit `started_at` ihr Abstand vergangen ist. Die Zeile
    entsteht beim ersten Lauf; Aufgaben entfernter Module bleiben stehen (nur Anzeige).
    """

    __tablename__ = "module_jobs"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id"),
        primary_key=True,
        server_default=text("auvo_current_tenant()"),
    )
    job_key: Mapped[str] = mapped_column(String(100), primary_key=True)  # <modul>.<name>
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
