"""Datenmodell Posteingang: Zugang je Benutzer, Ordner- und Nachrichten-Spiegel.

Der Mailserver (z. B. Stalwart) bleibt führend für Ordner und Flags; hier liegt nur der
Spiegel für Anzeige und Suche plus die ERP-eigenen Angaben (Zuordnung zu Parteien,
Status). Sichtbar ist immer nur das eigene Postfach (`user_id`).
"""

import uuid
from datetime import UTC, datetime

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import (
    ARRAY,
    BigInteger,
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
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

PROTOCOLS = ("auto", "jmap", "imap")
MESSAGE_STATUSES = ("new", "read", "archived", "ignored")
PASSWORD_PURPOSE = "posteingang-password"


def _ts():
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MailAccountConfig(TenantScoped, Base):
    """Zugangsdaten eines Benutzers zu seinem Postfach (Passwort nur verschlüsselt)."""

    __tablename__ = "posteingang_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_posteingang_accounts_user"),
        CheckConstraint("protocol IN ('auto', 'jmap', 'imap')", name="ck_posteingang_protocol"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    email_address: Mapped[str] = mapped_column(String(254), nullable=False)
    username: Mapped[str] = mapped_column(String(254), nullable=False)
    protocol: Mapped[str] = mapped_column(String(10), server_default=text("'auto'"), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    imap_port: Mapped[int] = mapped_column(Integer, server_default=text("993"), nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, server_default=text("587"), nullable=False)
    jmap_url: Mapped[str | None] = mapped_column(String(500))
    password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    signature: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    # Protokoll des letzten erfolgreichen Abgleichs (jmap|imap) und JMAP-Änderungsstand
    connected_protocol: Mapped[str | None] = mapped_column(String(10))
    jmap_state: Mapped[str | None] = mapped_column(String(500))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MailboxFolder(TenantScoped, Base):
    """Ordner eines Postfachs im Spiegel (Server-ID: JMAP-ID bzw. IMAP-Ordnername)."""

    __tablename__ = "posteingang_mailboxes"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "account_id", "server_id", name="uq_posteingang_mailboxes_server"
        ),
        CheckConstraint(
            "role IN ('system', 'inbox', 'sent', 'drafts', 'trash', 'archive', 'junk', 'user')",
            name="ck_posteingang_mailboxes_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("posteingang_accounts.id", ondelete="CASCADE"), nullable=False
    )
    server_id: Mapped[str] = mapped_column(String(500), nullable=False)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    role: Mapped[str] = mapped_column(String(20), server_default=text("'user'"), nullable=False)
    parent_server_id: Mapped[str | None] = mapped_column(String(500))
    unread_count: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    imap_uidvalidity: Mapped[int | None] = mapped_column(BigInteger)
    imap_last_uid: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class IncomingMessage(TenantScoped, Base):
    """Eine empfangene (oder gesendete, gespiegelte) Mail mit ERP-Zuordnung."""

    __tablename__ = "posteingang_messages"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "account_id", "dedupe_key", name="uq_posteingang_messages_dedupe"
        ),
        CheckConstraint(
            "status IN ('new', 'read', 'archived', 'ignored')", name="ck_posteingang_status"
        ),
        Index(
            "ix_posteingang_messages_party",
            "tenant_id",
            "party_id",
        ),
        Index(
            "ix_posteingang_messages_account_date",
            "tenant_id",
            "account_id",
            "received_at",
        ),
        # Unterhaltung: Antworten und Vorgänger über die Message-ID finden
        Index("ix_posteingang_messages_message_id", "account_id", "message_id_header"),
        Index("ix_posteingang_messages_in_reply_to", "account_id", "in_reply_to"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("posteingang_accounts.id", ondelete="CASCADE"), nullable=False
    )
    mailbox_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("posteingang_mailboxes.id", ondelete="SET NULL")
    )
    server_id: Mapped[str] = mapped_column(String(500), nullable=False)
    imap_uid: Mapped[int | None] = mapped_column(BigInteger)
    dedupe_key: Mapped[str] = mapped_column(String(500), nullable=False)
    message_id_header: Mapped[str | None] = mapped_column(String(500))
    in_reply_to: Mapped[str | None] = mapped_column(String(500))
    references_header: Mapped[str | None] = mapped_column(Text)
    sender_addr: Mapped[str | None] = mapped_column(String(254))
    sender_name: Mapped[str | None] = mapped_column(String(255))
    to_addrs: Mapped[list[str]] = mapped_column(
        ARRAY(String(254)), server_default=text("'{}'"), nullable=False
    )
    cc_addrs: Mapped[list[str]] = mapped_column(
        ARRAY(String(254)), server_default=text("'{}'"), nullable=False
    )
    # Blindkopie: nur bei eigenen Mails, steht nie in der verschickten Mail
    bcc_addrs: Mapped[list[str]] = mapped_column(
        ARRAY(String(254)), server_default=text("'{}'"), nullable=False
    )
    subject: Mapped[str | None] = mapped_column(String(1000))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    body_text: Mapped[str] = mapped_column(Text, server_default=text("''"), nullable=False)
    body_html: Mapped[str | None] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    seen: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    flagged: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    answered: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL")
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    suggestion_party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(10), server_default=text("'new'"), nullable=False)
    raw_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class IncomingAttachment(TenantScoped, Base):
    """Anhang einer empfangenen Mail; Inhalt verschlüsselt in der Dateiablage."""

    __tablename__ = "posteingang_attachments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("posteingang_messages.id", ondelete="CASCADE"), nullable=False
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(127), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    position: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    is_inline: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    cid: Mapped[str | None] = mapped_column(String(255))


class MessageLink(TenantScoped, Base):
    """Mail an einem Beleg abgelegt, z. B. eine Freigabe am Auftrag (seit 0.76). Ohne
    Fremdschlüssel auf den Beleg: Das Modul hängt nicht von den Aufträgen ab."""

    __tablename__ = "posteingang_links"
    __table_args__ = (
        UniqueConstraint("message_id", "kind", "doc_id", name="uq_posteingang_links"),
        Index("ix_posteingang_links_doc", "tenant_id", "kind", "doc_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("posteingang_messages.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(60), nullable=False)  # wie im Belegfluss
    doc_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = _ts()


def _now() -> datetime:
    return datetime.now(UTC)


audited(
    IncomingMessage,
    AuditSpec(
        action="posteingang.message",
        noun="Mail",
        label=lambda m: m.subject or "(ohne Betreff)",
        entity_type="posteingang.message",
        exclude=frozenset({"body_text", "body_html", "raw_file_id", "server_id", "dedupe_key"}),
    ),
)
