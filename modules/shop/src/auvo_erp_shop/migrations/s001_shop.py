"""Shop: Verbindungen und Zuordnungen

Revision ID: s001_shop
Revises:
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "s001_shop"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("shop",)
depends_on: str | Sequence[str] | None = "0030_dateizweck_posteingang"

TABLES = ("shop_connections", "shop_mappings")


def upgrade() -> None:
    op.create_table(
        "shop_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("system", sa.String(20), nullable=False),
        sa.Column("base_url", sa.String(500), nullable=False),
        sa.Column("username", sa.String(254)),
        sa.Column("client_id", sa.String(254)),
        sa.Column("secret_encrypted", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("secret2_encrypted", sa.Text()),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "system IN ('shopware', 'prestashop', 'shopify')", name="ck_shop_system"
        ),
    )
    enable_rls("shop_connections")

    op.create_table(
        "shop_mappings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "connection_id",
            sa.Uuid(),
            sa.ForeignKey("shop_connections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("external_id", sa.String(254), nullable=False),
        sa.Column("external_number", sa.String(254)),
        sa.Column("erp_id", sa.Uuid()),
        sa.Column("last_external_stock", sa.Numeric(14, 4)),
        sa.Column("last_pushed_stock", sa.Numeric(14, 4)),
        sa.Column("last_external_price", sa.Numeric(14, 4)),
        sa.Column("external_status", sa.String(100)),
        sa.Column("status_pushed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "last_sync_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "tenant_id", "connection_id", "kind", "external_id", name="uq_shop_mappings_ext"
        ),
        sa.CheckConstraint(
            "kind IN ('customer', 'product', 'order')", name="ck_shop_mappings_kind"
        ),
    )
    enable_rls("shop_mappings")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
