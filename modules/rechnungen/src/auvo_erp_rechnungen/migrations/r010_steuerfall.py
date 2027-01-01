"""Rechnungen ohne Umsatzsteuer: Steuerfall je Beleg, Ware oder Leistung je Position (seit 0.96)

Revision ID: r010_steuerfall
Revises: r009_ablauf
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "r010_steuerfall"
down_revision: str | Sequence[str] | None = "r009_ablauf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("rechnungen_invoices", sa.Column("tax_case", sa.String(20)))
    op.add_column("rechnungen_invoices", sa.Column("tax_reason", sa.String(200)))
    op.create_check_constraint(
        "ck_rechnungen_invoices_tax_case",
        "rechnungen_invoices",
        "tax_case IN ('eu', 'export', 'reverse', 'exempt')",
    )
    op.add_column(
        "rechnungen_lines",
        sa.Column("is_service", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("rechnungen_lines", "is_service")
    op.drop_constraint("ck_rechnungen_invoices_tax_case", "rechnungen_invoices", type_="check")
    op.drop_column("rechnungen_invoices", "tax_reason")
    op.drop_column("rechnungen_invoices", "tax_case")
