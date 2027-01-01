"""Märkte: Sortiment und Produkte in PayPal POS

Revision ID: mk002_sortiment
Revises: mk001_maerkte
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "mk002_sortiment"
down_revision: str | Sequence[str] | None = "mk001_maerkte"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "maerkte_assortment",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "market_id",
            sa.Uuid(),
            sa.ForeignKey("maerkte_markets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("price", sa.Numeric(12, 2)),
        sa.Column("packed", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("tenant_id", "market_id", "item_id", name="uq_maerkte_assortment_item"),
        sa.CheckConstraint("quantity > 0", name="ck_maerkte_assortment_quantity"),
        sa.CheckConstraint("price >= 0", name="ck_maerkte_assortment_price"),
    )
    op.create_index("ix_maerkte_assortment_market_id", "maerkte_assortment", ["market_id"])
    op.create_table(
        "maerkte_products",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("item_id", sa.Uuid()),
        sa.Column("special", sa.String(10)),
        sa.Column("product_uuid", sa.String(36), nullable=False),
        sa.Column("variant_uuid", sa.String(36), nullable=False),
        sa.Column("pushed", sa.Text()),
        sa.Column("pushed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "item_id", name="uq_maerkte_products_item"),
        sa.UniqueConstraint("tenant_id", "special", name="uq_maerkte_products_special"),
        sa.UniqueConstraint("tenant_id", "variant_uuid", name="uq_maerkte_products_variant"),
        sa.CheckConstraint(
            "(item_id IS NULL) <> (special IS NULL)", name="ck_maerkte_products_kind"
        ),
    )
    enable_rls("maerkte_assortment")
    enable_rls("maerkte_products")


def downgrade() -> None:
    op.drop_table("maerkte_products")
    op.drop_table("maerkte_assortment")
