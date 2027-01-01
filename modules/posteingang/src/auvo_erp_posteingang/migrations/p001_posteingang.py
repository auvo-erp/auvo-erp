"""Posteingang: Zugang je Benutzer, Ordner- und Nachrichten-Spiegel

Revision ID: p001_posteingang
Revises:
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "p001_posteingang"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("posteingang",)
# braucht Benutzer und Parteien des Kerns sowie die Dateiablage (Zweck incoming_mail)
depends_on: str | Sequence[str] | None = "0030_dateizweck_posteingang"

TABLES = (
    "posteingang_accounts",
    "posteingang_mailboxes",
    "posteingang_messages",
    "posteingang_attachments",
)


def _ts(name: str, default: bool = False) -> sa.Column:
    if default:
        return sa.Column(
            name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        )
    return sa.Column(name, sa.DateTime(timezone=True))


def upgrade() -> None:
    op.create_table(
        "posteingang_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("email_address", sa.String(254), nullable=False),
        sa.Column("username", sa.String(254), nullable=False),
        sa.Column("protocol", sa.String(10), server_default=sa.text("'auto'"), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("imap_port", sa.Integer(), server_default=sa.text("993"), nullable=False),
        sa.Column("smtp_port", sa.Integer(), server_default=sa.text("587"), nullable=False),
        sa.Column("jmap_url", sa.String(500)),
        sa.Column("password_encrypted", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("connected_protocol", sa.String(10)),
        sa.Column("jmap_state", sa.String(500)),
        _ts("last_sync_at"),
        sa.Column("last_error", sa.Text()),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_posteingang_accounts_user"),
        sa.CheckConstraint("protocol IN ('auto', 'jmap', 'imap')", name="ck_posteingang_protocol"),
    )
    enable_rls("posteingang_accounts")

    op.create_table(
        "posteingang_mailboxes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("posteingang_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("server_id", sa.String(500), nullable=False),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column("role", sa.String(20), server_default=sa.text("'user'"), nullable=False),
        sa.Column("parent_server_id", sa.String(500)),
        sa.Column("unread_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("imap_uidvalidity", sa.BigInteger()),
        sa.Column("imap_last_uid", sa.BigInteger()),
        _ts("updated_at", default=True),
        sa.UniqueConstraint(
            "tenant_id", "account_id", "server_id", name="uq_posteingang_mailboxes_server"
        ),
        sa.CheckConstraint(
            "role IN ('system', 'inbox', 'sent', 'drafts', 'trash', 'archive', 'junk', 'user')",
            name="ck_posteingang_mailboxes_role",
        ),
    )
    enable_rls("posteingang_mailboxes")

    op.create_table(
        "posteingang_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("posteingang_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "mailbox_id",
            sa.Uuid(),
            sa.ForeignKey("posteingang_mailboxes.id", ondelete="SET NULL"),
        ),
        sa.Column("server_id", sa.String(500), nullable=False),
        sa.Column("imap_uid", sa.BigInteger()),
        sa.Column("dedupe_key", sa.String(500), nullable=False),
        sa.Column("message_id_header", sa.String(500)),
        sa.Column("in_reply_to", sa.String(500)),
        sa.Column("references_header", sa.Text()),
        sa.Column("sender_addr", sa.String(254)),
        sa.Column("sender_name", sa.String(255)),
        sa.Column(
            "to_addrs", sa.ARRAY(sa.String(254)), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column(
            "cc_addrs", sa.ARRAY(sa.String(254)), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("subject", sa.String(1000)),
        _ts("received_at"),
        sa.Column("body_text", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("body_html", sa.Text()),
        sa.Column("size", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("seen", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("flagged", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("answered", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")),
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="SET NULL")),
        sa.Column(
            "suggestion_party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")
        ),
        sa.Column("status", sa.String(10), server_default=sa.text("'new'"), nullable=False),
        sa.Column("raw_file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="SET NULL")),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.UniqueConstraint(
            "tenant_id", "account_id", "dedupe_key", name="uq_posteingang_messages_dedupe"
        ),
        sa.CheckConstraint(
            "status IN ('new', 'read', 'archived', 'ignored')", name="ck_posteingang_status"
        ),
    )
    enable_rls("posteingang_messages")
    op.create_index(
        "ix_posteingang_messages_party", "posteingang_messages", ["tenant_id", "party_id"]
    )
    op.create_index(
        "ix_posteingang_messages_account_date",
        "posteingang_messages",
        ["tenant_id", "account_id", "received_at"],
    )

    op.create_table(
        "posteingang_attachments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "message_id",
            sa.Uuid(),
            sa.ForeignKey("posteingang_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(127), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_inline", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("cid", sa.String(255)),
    )
    enable_rls("posteingang_attachments")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
