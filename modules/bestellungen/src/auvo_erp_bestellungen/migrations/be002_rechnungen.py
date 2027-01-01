"""Eingangsrechnungen zu Bestellungen zuordnen (0.73)

Revision ID: be002_rechnungen
Revises: be001_bestellungen
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "be002_rechnungen"
down_revision: str | Sequence[str] | None = "be001_bestellungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("bestellungen_invoices", "bestellungen_invoice_lines")


def upgrade() -> None:
    op.create_table(
        "bestellungen_invoices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("bestellungen_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.UniqueConstraint("order_id", "invoice_id", name="uq_bestellungen_invoices"),
    )
    op.create_index("ix_bestellungen_invoices_invoice", "bestellungen_invoices", ["invoice_id"])
    op.create_table(
        "bestellungen_invoice_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column(
            "order_line_id", sa.Uuid(), sa.ForeignKey("bestellungen_lines.id", ondelete="CASCADE")
        ),
        sa.UniqueConstraint("invoice_id", "position", name="uq_bestellungen_invoice_lines"),
    )
    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
