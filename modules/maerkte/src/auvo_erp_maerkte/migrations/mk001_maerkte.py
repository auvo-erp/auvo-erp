"""Märkte: Zugang zu PayPal POS, Märkte, Verkäufe

Revision ID: mk001_maerkte
Revises:
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "mk001_maerkte"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("maerkte",)
depends_on: str | Sequence[str] | None = "0034_mfa_sperre"

TABLES = ("maerkte_accounts", "maerkte_markets", "maerkte_sales", "maerkte_sale_lines")


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "maerkte_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("client_id", sa.String(100), nullable=False),
        sa.Column("key_encrypted", sa.Text(), nullable=False),
        _created(),
        sa.UniqueConstraint("tenant_id", name="uq_maerkte_accounts_tenant"),
    )
    op.create_table(
        "maerkte_markets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("location", sa.String(200)),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("booth_fee", sa.Numeric(10, 2)),
        sa.Column("note", sa.Text()),
        sa.Column("fetched_at", sa.DateTime(timezone=True)),
        _created(),
        sa.CheckConstraint("date_to >= date_from", name="ck_maerkte_markets_days"),
        sa.CheckConstraint("booth_fee >= 0", name="ck_maerkte_markets_fee"),
    )
    op.create_table(
        "maerkte_sales",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "market_id",
            sa.Uuid(),
            sa.ForeignKey("maerkte_markets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(64), nullable=False),
        sa.Column("number", sa.Integer()),
        sa.Column("sold_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("cash", sa.Numeric(12, 2), nullable=False),
        sa.Column("card", sa.Numeric(12, 2), nullable=False),
        sa.Column("other", sa.Numeric(12, 2), nullable=False),
        sa.Column("refund", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("tenant_id", "external_id", name="uq_maerkte_sales_external"),
    )
    op.create_index("ix_maerkte_sales_market_id", "maerkte_sales", ["market_id"])
    op.create_table(
        "maerkte_sale_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "sale_id",
            sa.Uuid(),
            sa.ForeignKey("maerkte_sales.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("sku", sa.String(100)),
        sa.Column("barcode", sa.String(100)),
        sa.Column("variant_uuid", sa.String(64)),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("assignment", sa.String(10), nullable=False),
        sa.Column("item_id", sa.Uuid()),
        sa.CheckConstraint(
            "assignment IN ('open', 'item', 'none')", name="ck_maerkte_sale_lines_assignment"
        ),
        sa.CheckConstraint(
            "(assignment = 'item') = (item_id IS NOT NULL)", name="ck_maerkte_sale_lines_item"
        ),
    )
    op.create_index("ix_maerkte_sale_lines_sale_id", "maerkte_sale_lines", ["sale_id"])
    op.create_index("ix_maerkte_sale_lines_item_id", "maerkte_sale_lines", ["item_id"])
    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
