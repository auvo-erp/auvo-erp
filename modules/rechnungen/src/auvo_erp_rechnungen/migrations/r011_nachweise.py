"""Nachweise für steuerfreie Lieferungen und die USt-IdNr. des Kunden an der Rechnung (seit 0.98)

Revision ID: r011_nachweise
Revises: r010_steuerfall
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "r011_nachweise"
down_revision: str | Sequence[str] | None = "r010_steuerfall"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("rechnungen_invoices", sa.Column("vat_id", sa.String(20)))
    op.create_table(
        "rechnungen_proofs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "invoice_id",
            sa.Uuid(),
            sa.ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('entry', 'export', 'other')", name="ck_rechnungen_proofs_kind"
        ),
        sa.UniqueConstraint("invoice_id", "sha256", name="uq_rechnungen_proofs_content"),
    )
    op.create_index("ix_rechnungen_proofs_invoice_id", "rechnungen_proofs", ["invoice_id"])
    enable_rls("rechnungen_proofs")


def downgrade() -> None:
    op.drop_table("rechnungen_proofs")
    op.drop_column("rechnungen_invoices", "vat_id")
