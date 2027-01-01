"""Kundenmail: Dateiablage, Anhänge, Kundenvorlagen, Ansprechpartner an Mails

Revision ID: 0010_kundenmail
Revises: 0009_einladung_annehmen
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_kundenmail"
down_revision: str | Sequence[str] | None = "0009_einladung_annehmen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ["files", "mail_attachments", "mail_customer_templates"]


def _tenant_col() -> sa.Column:
    return sa.Column(
        "tenant_id",
        sa.Uuid(),
        sa.ForeignKey("tenants.id"),
        server_default=sa.text("auvo_current_tenant()"),
        nullable=False,
    )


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
        "files",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("purpose", sa.String(30), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(127), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("purpose IN ('mail_attachment')", name="ck_files_purpose"),
        sa.CheckConstraint("size >= 0", name="ck_files_size"),
    )
    op.create_table(
        "mail_attachments",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "mail_id",
            sa.Uuid(),
            sa.ForeignKey("mail_outbox.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.create_index("ix_mail_attachments_mail_id", "mail_attachments", ["mail_id"])
    op.create_index("ix_mail_attachments_file_id", "mail_attachments", ["file_id"])
    op.create_table(
        "mail_customer_templates",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("purpose", sa.String(30), server_default=sa.text("'general'"), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "name", name="uq_mail_customer_templates_tenant_name"),
    )
    op.add_column(
        "mail_outbox",
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="SET NULL")),
    )
    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    op.drop_column("mail_outbox", "contact_id")
    for table in reversed(TABLES):
        op.drop_table(table)
