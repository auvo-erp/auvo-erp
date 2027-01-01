"""Datenmodell Kundenportal."""

import uuid
from datetime import datetime

from auvo_erp.core_api import Base, TenantScoped
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column


class PortalLink(TenantScoped, Base):
    """Zugang zu genau einem Vorgang eines anderen Moduls."""

    __tablename__ = "portal_links"
    __table_args__ = (Index("ix_portal_links_target", "tenant_id", "kind", "target_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # nur die Prüfsumme; der Link selbst steht allein in der Mail an den Kunden
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    # Art des Vorgangs, z. B. „auftraege.approval“, und dessen ID (kein Fremdschlüssel)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sent_to: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


DOCUMENT_KINDS = ("terms", "withdrawal", "warranty")


class PortalDocument(TenantScoped, Base):
    """Rechtstext für Kunden (seit 0.86). Eine neue Datei ersetzt die alte; ersetzte bleiben, weil
    frühere Verträge sich auf sie beziehen."""

    __tablename__ = "portal_documents"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('terms', 'withdrawal', 'warranty')", name="ck_portal_documents_kind"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PortalWithdrawal(TenantScoped, Base):
    """Widerruf eines Verbrauchers (seit 0.86, § 356a BGB), so wie er abgeschickt wurde."""

    __tablename__ = "portal_withdrawals"
    __table_args__ = (Index("ix_portal_withdrawals_received", "tenant_id", "received_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    contract: Mapped[str] = mapped_column(String(200), nullable=False)
    # nur ein Teil des Vertrags; leer: alles
    scope: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # erkannter Vertrag und Kunde; None: bitte von Hand zuordnen
    kind: Mapped[str | None] = mapped_column(String(50))
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    path: Mapped[str | None] = mapped_column(String(200))
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL"), index=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handled_by: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)


class PortalAccess(TenantScoped, Base):
    """Freischaltung für die Übersicht (seit 0.87): ein Ansprechpartner oder, ohne `contact_id`,
    die allgemeine Adresse des Kunden. Die Adresse selbst steht nur im Kundenstamm."""

    __tablename__ = "portal_access"
    __table_args__ = (
        UniqueConstraint(
            "party_id",
            "contact_id",
            name="uq_portal_access_person",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    invited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PortalCode(TenantScoped, Base):
    """Angeforderter Einmalcode. Gilt nur im Browser, der ihn angefordert hat."""

    __tablename__ = "portal_codes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PortalSession(TenantScoped, Base):
    """Angemeldeter Kunde. Gespeichert ist nur die Prüfsumme des Cookies."""

    __tablename__ = "portal_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
