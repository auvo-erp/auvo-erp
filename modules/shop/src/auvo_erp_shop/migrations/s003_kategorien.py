"""Shop: Kategorien im ERP führen

Revision ID: s003_kategorien
Revises: s002_erp_fuehrt
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "s003_kategorien"
down_revision: str | Sequence[str] | None = "s002_erp_fuehrt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("shop_connections", sa.Column("category_root_id", sa.String(64)))
    op.add_column(
        "shop_products",
        sa.Column(
            "adopt_categories", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    # schon gefundene Produkte: Kategorien beim nächsten Abgleich aus dem Shop übernehmen
    op.execute("UPDATE shop_products SET adopt_categories = true WHERE external_id IS NOT NULL")

    op.create_table(
        "shop_categories",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "connection_id",
            sa.Uuid(),
            sa.ForeignKey("shop_connections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("parent_id", sa.Uuid(), sa.ForeignKey("shop_categories.id", ondelete="CASCADE")),
        sa.Column("external_id", sa.String(64)),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("managed", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_shop_categories_connection_id", "shop_categories", ["connection_id"])
    op.create_index("ix_shop_categories_parent_id", "shop_categories", ["parent_id"])
    op.create_index(
        "uq_shop_categories_ext",
        "shop_categories",
        ["tenant_id", "connection_id", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    enable_rls("shop_categories")

    op.create_table(
        "shop_product_categories",
        tenant_column(),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("shop_products.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "category_id",
            sa.Uuid(),
            sa.ForeignKey("shop_categories.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index(
        "ix_shop_product_categories_category_id", "shop_product_categories", ["category_id"]
    )
    enable_rls("shop_product_categories")


def downgrade() -> None:
    op.drop_table("shop_product_categories")
    op.drop_table("shop_categories")
    op.drop_column("shop_products", "adopt_categories")
    op.drop_column("shop_connections", "category_root_id")
