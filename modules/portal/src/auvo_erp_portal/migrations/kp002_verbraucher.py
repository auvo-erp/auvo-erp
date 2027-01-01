"""Kundenportal: Rechtstexte und Widerrufe von Verbrauchern

Revision ID: kp002_verbraucher
Revises: kp001_portal
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "kp002_verbraucher"
down_revision: str | Sequence[str] | None = "kp001_portal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "portal_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("replaced_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "kind IN ('terms', 'withdrawal', 'warranty')", name="ck_portal_documents_kind"
        ),
    )
    enable_rls("portal_documents")
    op.create_table(
        "portal_withdrawals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("contract", sa.String(200), nullable=False),
        sa.Column("scope", sa.Text()),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(50)),
        sa.Column("target_id", sa.Uuid()),
        sa.Column("path", sa.String(200)),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")),
        sa.Column("handled_at", sa.DateTime(timezone=True)),
        sa.Column("handled_by", sa.String(200)),
        sa.Column("note", sa.Text()),
    )
    op.create_index(
        "ix_portal_withdrawals_received", "portal_withdrawals", ["tenant_id", "received_at"]
    )
    op.create_index("ix_portal_withdrawals_party_id", "portal_withdrawals", ["party_id"])
    enable_rls("portal_withdrawals")


def downgrade() -> None:
    op.drop_table("portal_withdrawals")
    op.drop_table("portal_documents")
