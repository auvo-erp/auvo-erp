"""Mail: Konten je Zweck, eigene Vorlagen, Postausgang mit Archiv

Revision ID: 0008_mail
Revises: 0007_audit_log
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0008_mail"
down_revision: str | Sequence[str] | None = "0007_audit_log"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ["mail_accounts", "mail_templates", "mail_outbox"]


def _tenant_col() -> sa.Column:
    return sa.Column(
        "tenant_id",
        sa.Uuid(),
        sa.ForeignKey("tenants.id"),
        server_default=sa.text("auvo_current_tenant()"),
        nullable=False,
    )


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        "USING (tenant_id = auvo_current_tenant()) "
        "WITH CHECK (tenant_id = auvo_current_tenant())"
    )


def upgrade() -> None:
    op.create_table(
        "mail_accounts",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("purpose", sa.String(30), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("security", sa.String(10), nullable=False),
        sa.Column("username", sa.String(255)),
        sa.Column("password_encrypted", sa.Text()),
        sa.Column("from_name", sa.String(100), nullable=False),
        sa.Column("from_address", sa.String(254), nullable=False),
        sa.Column("reply_to", sa.String(254)),
        sa.Column("signature", sa.Text()),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "purpose", name="uq_mail_accounts_tenant_purpose"),
        sa.CheckConstraint("purpose ~ '^[a-z][a-z0-9_]{1,29}$'", name="ck_mail_accounts_purpose"),
        sa.CheckConstraint("security IN ('starttls', 'ssl')", name="ck_mail_accounts_security"),
        sa.CheckConstraint("port BETWEEN 1 AND 65535", name="ck_mail_accounts_port"),
    )
    op.create_table(
        "mail_templates",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("key", sa.String(50), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "key", name="uq_mail_templates_tenant_key"),
    )
    op.create_table(
        "mail_outbox",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("purpose", sa.String(30), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column(
            "category", sa.String(20), server_default=sa.text("'transactional'"), nullable=False
        ),
        sa.Column("status", sa.String(10), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("mail_accounts.id", ondelete="SET NULL")),
        sa.Column("from_address", sa.String(254)),
        sa.Column("to_addrs", ARRAY(sa.String(254)), nullable=False),
        sa.Column(
            "cc_addrs", ARRAY(sa.String(254)), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column(
            "bcc_addrs", ARRAY(sa.String(254)), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("body_html", sa.Text()),
        sa.Column("template_key", sa.String(50)),
        sa.Column("message_id", sa.String(255)),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "send_after", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('queued', 'sending', 'sent', 'failed', 'cancelled')",
            name="ck_mail_outbox_status",
        ),
        sa.CheckConstraint("kind IN ('internal', 'external')", name="ck_mail_outbox_kind"),
        sa.CheckConstraint(
            "category IN ('transactional', 'marketing')", name="ck_mail_outbox_category"
        ),
    )
    op.create_index("ix_mail_outbox_status_send_after", "mail_outbox", ["status", "send_after"])
    op.create_index("ix_mail_outbox_party_id", "mail_outbox", ["party_id"])
    op.create_index("ix_mail_outbox_tenant_created", "mail_outbox", ["tenant_id", "created_at"])
    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
