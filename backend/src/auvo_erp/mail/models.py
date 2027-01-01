"""Mail: Konten (SMTP) je Mandant und Zweck, eigene Vorlagen, Postausgang mit Archiv."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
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
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..tenants.models import TenantScoped


def _now() -> datetime:
    return datetime.now(UTC)


class _Timestamps:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MailAccount(TenantScoped, _Timestamps, Base):
    """SMTP-Zugang für einen Zweck, z. B. „system“ (noreply@) oder „invoice“ (rechnung@).

    Fehlt das Konto für einen Zweck, wird das Konto „general“ genommen.
    """

    __tablename__ = "mail_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "purpose", name="uq_mail_accounts_tenant_purpose"),
        CheckConstraint("purpose ~ '^[a-z][a-z0-9_]{1,29}$'", name="ck_mail_accounts_purpose"),
        CheckConstraint("security IN ('starttls', 'ssl')", name="ck_mail_accounts_security"),
        CheckConstraint("port BETWEEN 1 AND 65535", name="ck_mail_accounts_port"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    purpose: Mapped[str] = mapped_column(String(30), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    # Nur verschlüsselt: STARTTLS (meist Port 587) oder SSL/TLS (meist 465)
    security: Mapped[str] = mapped_column(String(10), nullable=False)
    username: Mapped[str | None] = mapped_column(String(255))
    # Verschlüsselt mit AUVO_SECRET_KEY
    password_encrypted: Mapped[str | None] = mapped_column(Text)
    from_name: Mapped[str] = mapped_column(String(100), nullable=False)
    from_address: Mapped[str] = mapped_column(String(254), nullable=False)
    reply_to: Mapped[str | None] = mapped_column(String(254))
    signature: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)


class MailTemplate(TenantScoped, _Timestamps, Base):
    """Angepasster Text einer Vorlage. Ohne Eintrag gilt der mitgelieferte Standardtext."""

    __tablename__ = "mail_templates"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_mail_templates_tenant_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(50), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)


class OutboxMail(TenantScoped, Base):
    """Zu sendende bzw. gesendete Mail. Gesendete bleiben als Archiv (Fristen je `kind`)."""

    __tablename__ = "mail_outbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'sending', 'sent', 'failed', 'cancelled')",
            name="ck_mail_outbox_status",
        ),
        CheckConstraint("kind IN ('internal', 'external')", name="ck_mail_outbox_kind"),
        CheckConstraint(
            "category IN ('transactional', 'marketing')", name="ck_mail_outbox_category"
        ),
        Index("ix_mail_outbox_status_send_after", "status", "send_after"),
        Index("ix_mail_outbox_party_id", "party_id"),
        Index("ix_mail_outbox_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    purpose: Mapped[str] = mapped_column(String(30), nullable=False)
    # internal: an eigene Benutzer (12 Monate); external: an Kunden u. a. (6 Jahre)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    # marketing: unterliegt der Werbesperre
    category: Mapped[str] = mapped_column(
        String(20), server_default=text("'transactional'"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(10), server_default=text("'queued'"), nullable=False)
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mail_accounts.id", ondelete="SET NULL")
    )
    from_address: Mapped[str | None] = mapped_column(String(254))
    to_addrs: Mapped[list[str]] = mapped_column(ARRAY(String(254)), nullable=False)
    cc_addrs: Mapped[list[str]] = mapped_column(
        ARRAY(String(254)), server_default=text("'{}'"), nullable=False
    )
    bcc_addrs: Mapped[list[str]] = mapped_column(
        ARRAY(String(254)), server_default=text("'{}'"), nullable=False
    )
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    body_html: Mapped[str | None] = mapped_column(Text)
    template_key: Mapped[str | None] = mapped_column(String(50))
    message_id: Mapped[str | None] = mapped_column(String(255))
    # Bezug: Partei (Kommunikations-Historie) bzw. Benutzer (interne Mails)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL")
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    send_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MailAttachment(TenantScoped, Base):
    """Anhang einer Mail. Gehört zum Archiv und wird mit der Mail aufgeräumt."""

    __tablename__ = "mail_attachments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mail_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mail_outbox.id", ondelete="CASCADE"), index=True, nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)


class CustomerTemplate(TenantScoped, _Timestamps, Base):
    """Eigene Vorlage für Mails an Kunden (z. B. „Unterlagen anfordern“)."""

    __tablename__ = "mail_customer_templates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_mail_customer_templates_tenant_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Vorgeschlagenes Mailkonto (Zweck), z. B. general, offer, invoice
    purpose: Mapped[str] = mapped_column(
        String(30), server_default=text("'general'"), nullable=False
    )
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
