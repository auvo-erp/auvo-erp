"""Märkte: Kassenabgleich, Gebühren, Steuersatz, Anzahlungen, Lagerbuchung

Revision ID: mk003_abschluss
Revises: mk002_sortiment
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "mk003_abschluss"
down_revision: str | Sequence[str] | None = "mk002_sortiment"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LINES = "maerkte_sale_lines"


def upgrade() -> None:
    op.add_column("maerkte_sales", sa.Column("payment_ids", JSONB()))
    op.add_column("maerkte_sales", sa.Column("fee", sa.Numeric(12, 2)))
    op.add_column(LINES, sa.Column("tax_rate", sa.Numeric(5, 2)))
    op.add_column(LINES, sa.Column("invoice_id", sa.Uuid()))
    op.add_column(LINES, sa.Column("payment_id", sa.Uuid()))
    op.add_column(
        LINES,
        sa.Column("stock_booked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.drop_constraint("ck_maerkte_sale_lines_assignment", LINES)
    op.create_check_constraint(
        "ck_maerkte_sale_lines_assignment",
        LINES,
        "assignment IN ('open', 'item', 'none', 'deposit')",
    )
    op.create_check_constraint(
        "ck_maerkte_sale_lines_deposit",
        LINES,
        "(assignment = 'deposit') = (payment_id IS NOT NULL AND invoice_id IS NOT NULL)",
    )
    op.create_table(
        "maerkte_closings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("market_id", sa.Uuid(), sa.ForeignKey("maerkte_markets.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("opening", sa.Numeric(12, 2), nullable=False),
        sa.Column("cash_sales", sa.Numeric(12, 2), nullable=False),
        sa.Column("paid_in", sa.Numeric(12, 2), nullable=False),
        sa.Column("paid_out", sa.Numeric(12, 2), nullable=False),
        sa.Column("counted", sa.Numeric(12, 2), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("created_by", sa.Uuid()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "market_id", "day", name="uq_maerkte_closings_day"),
    )
    op.create_index("ix_maerkte_closings_market_id", "maerkte_closings", ["market_id"])
    enable_rls("maerkte_closings")


def downgrade() -> None:
    op.drop_table("maerkte_closings")
    op.execute(f"UPDATE {LINES} SET assignment = 'open' WHERE assignment = 'deposit'")
    op.drop_constraint("ck_maerkte_sale_lines_deposit", LINES)
    op.drop_constraint("ck_maerkte_sale_lines_assignment", LINES)
    op.create_check_constraint(
        "ck_maerkte_sale_lines_assignment", LINES, "assignment IN ('open', 'item', 'none')"
    )
    for column in ("stock_booked", "payment_id", "invoice_id", "tax_rate"):
        op.drop_column(LINES, column)
    op.drop_column("maerkte_sales", "fee")
    op.drop_column("maerkte_sales", "payment_ids")
