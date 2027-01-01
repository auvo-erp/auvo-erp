"""Shop: ERP führt die Artikel; Artikel-Zuordnungen, Kunden und Bestellungen mit Status

Revision ID: s002_erp_fuehrt
Revises: s001_shop
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "s002_erp_fuehrt"
down_revision: str | Sequence[str] | None = "s001_shop"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _connection() -> sa.Column:
    return sa.Column(
        "connection_id",
        sa.Uuid(),
        sa.ForeignKey("shop_connections.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.add_column("shop_connections", sa.Column("sales_channel_id", sa.String(64)))
    op.add_column("shop_connections", sa.Column("orders_since", sa.Date()))
    op.add_column("shop_connections", sa.Column("orders_watermark", sa.DateTime(timezone=True)))
    op.add_column("shop_connections", sa.Column("last_result", postgresql.JSONB()))
    # bisherige Zuordnungen (Entwicklungsstand, nie produktiv) entfallen
    op.drop_table("shop_mappings")

    op.create_table(
        "shop_products",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _connection(),
        sa.Column("item_id", sa.Uuid()),
        sa.Column("external_id", sa.String(254)),
        sa.Column("external_parent_id", sa.String(254)),
        sa.Column("is_variant", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("sku", sa.String(254)),
        sa.Column("name", sa.String(400)),
        sa.Column("pushed_hash", sa.String(64)),
        sa.Column("pushed_stock", sa.Numeric(14, 4)),
        sa.Column("last_error", sa.Text()),
        _now("created_at"),
        _now("updated_at"),
    )
    op.create_index("ix_shop_products_connection_id", "shop_products", ["connection_id"])
    op.create_index(
        "uq_shop_products_ext",
        "shop_products",
        ["tenant_id", "connection_id", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    op.create_index(
        "uq_shop_products_item",
        "shop_products",
        ["tenant_id", "connection_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("item_id IS NOT NULL"),
    )
    enable_rls("shop_products")

    op.create_table(
        "shop_customers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _connection(),
        sa.Column("external_id", sa.String(254), nullable=False),
        sa.Column("party_id", sa.Uuid(), nullable=False),
        _now("created_at"),
        sa.UniqueConstraint(
            "tenant_id", "connection_id", "external_id", name="uq_shop_customers_ext"
        ),
    )
    op.create_index("ix_shop_customers_connection_id", "shop_customers", ["connection_id"])
    enable_rls("shop_customers")

    op.create_table(
        "shop_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _connection(),
        sa.Column("external_id", sa.String(254), nullable=False),
        sa.Column("number", sa.String(100)),
        sa.Column("ordered_at", sa.DateTime(timezone=True)),
        sa.Column("customer_name", sa.String(300)),
        sa.Column("total_gross", sa.Numeric(14, 2)),
        sa.Column("shop_state", sa.String(50)),
        sa.Column("payment_state", sa.String(50)),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("message", sa.Text()),
        sa.Column("order_id", sa.Uuid()),
        sa.Column("data", postgresql.JSONB()),
        sa.Column("status_pushed_at", sa.DateTime(timezone=True)),
        _now("created_at"),
        _now("updated_at"),
        sa.UniqueConstraint("tenant_id", "connection_id", "external_id", name="uq_shop_orders_ext"),
        sa.CheckConstraint(
            "state IN ('imported', 'review', 'skipped')", name="ck_shop_orders_state"
        ),
    )
    op.create_index("ix_shop_orders_connection_id", "shop_orders", ["connection_id"])
    enable_rls("shop_orders")


def downgrade() -> None:
    for table in ("shop_orders", "shop_customers", "shop_products"):
        op.drop_table(table)
    op.create_table(
        "shop_mappings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _connection(),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("external_id", sa.String(254), nullable=False),
        sa.Column("external_number", sa.String(254)),
        sa.Column("erp_id", sa.Uuid()),
        sa.Column("last_external_stock", sa.Numeric(14, 4)),
        sa.Column("last_pushed_stock", sa.Numeric(14, 4)),
        sa.Column("last_external_price", sa.Numeric(14, 4)),
        sa.Column("external_status", sa.String(100)),
        sa.Column("status_pushed_at", sa.DateTime(timezone=True)),
        _now("last_sync_at"),
        sa.UniqueConstraint(
            "tenant_id", "connection_id", "kind", "external_id", name="uq_shop_mappings_ext"
        ),
        sa.CheckConstraint(
            "kind IN ('customer', 'product', 'order')", name="ck_shop_mappings_kind"
        ),
    )
    enable_rls("shop_mappings")
    for column in ("last_result", "orders_watermark", "orders_since", "sales_channel_id"):
        op.drop_column("shop_connections", column)
