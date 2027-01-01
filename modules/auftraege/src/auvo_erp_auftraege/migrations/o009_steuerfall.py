"""Aufträge ohne Umsatzsteuer: Steuerfall je Beleg, Ware oder Leistung je Position (seit 0.96)

Revision ID: o009_steuerfall
Revises: o008_bezeichnung
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "o009_steuerfall"
down_revision: str | Sequence[str] | None = "o008_bezeichnung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("auftraege_orders", sa.Column("tax_case", sa.String(20)))
    op.add_column("auftraege_orders", sa.Column("tax_reason", sa.String(200)))
    op.create_check_constraint(
        "ck_auftraege_orders_tax_case",
        "auftraege_orders",
        "tax_case IN ('eu', 'export', 'reverse', 'exempt')",
    )
    op.add_column(
        "auftraege_lines",
        sa.Column("is_service", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("auftraege_lines", "is_service")
    op.drop_constraint("ck_auftraege_orders_tax_case", "auftraege_orders", type_="check")
    op.drop_column("auftraege_orders", "tax_reason")
    op.drop_column("auftraege_orders", "tax_case")
