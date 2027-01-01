"""Aufträge: Druckfreigabe durch den Kunden, je Fassung mit ihren Dateien

Revision ID: o005_druckfreigabe
Revises: o004_teillieferungen
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "o005_druckfreigabe"
down_revision: str | Sequence[str] | None = "o004_teillieferungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auftraege_approvals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("message", sa.Text()),
        sa.Column("sent_to", sa.Text()),
        sa.Column("notify_email", sa.String(254)),
        sa.Column("answered_at", sa.DateTime(timezone=True)),
        sa.Column("answered_name", sa.String(120)),
        sa.Column("comment", sa.Text()),
        sa.Column("via_portal", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('waiting', 'approved', 'changes', 'withdrawn')",
            name="ck_auftraege_approvals_status",
        ),
        sa.UniqueConstraint("order_id", "version", name="uq_auftraege_approvals_version"),
    )
    enable_rls("auftraege_approvals")
    op.create_table(
        "auftraege_approval_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "approval_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_approvals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "order_file_id", sa.Uuid(), sa.ForeignKey("auftraege_files.id", ondelete="SET NULL")
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
    )
    op.create_index(
        "ix_auftraege_approval_files_approval_id", "auftraege_approval_files", ["approval_id"]
    )
    op.create_index(
        "ix_auftraege_approval_files_order_file_id", "auftraege_approval_files", ["order_file_id"]
    )
    enable_rls("auftraege_approval_files")


def downgrade() -> None:
    op.drop_table("auftraege_approval_files")
    op.drop_table("auftraege_approvals")
