"""Artikel: Artikel und Varianten, Warengruppen, Merkmale, Staffelpreise, Bilder

Revision ID: a001_artikel
Revises:
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "a001_artikel"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("artikel",)
# braucht den Dateizweck "image" und die Objekte eigener Felder aus Modulen
depends_on: str | Sequence[str] | None = "0017_modulfelder_bilder"

TABLES = (
    "artikel_categories",
    "artikel_attributes",
    "artikel_attribute_values",
    "artikel_items",
    "artikel_price_tiers",
    "artikel_item_options",
    "artikel_images",
)


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), primary_key=True)


def upgrade() -> None:
    op.create_table(
        "artikel_categories",
        _id(),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "name", name="uq_artikel_categories_name"),
    )

    op.create_table(
        "artikel_attributes",
        _id(),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "name", name="uq_artikel_attributes_name"),
    )

    op.create_table(
        "artikel_attribute_values",
        _id(),
        tenant_column(),
        sa.Column(
            "attribute_id",
            sa.Uuid(),
            sa.ForeignKey("artikel_attributes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("code", sa.String(10), nullable=False),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "tenant_id", "attribute_id", "code", name="uq_artikel_attribute_values_code"
        ),
    )
    op.create_index(
        "ix_artikel_attribute_values_attribute_id", "artikel_attribute_values", ["attribute_id"]
    )

    op.create_table(
        "artikel_items",
        _id(),
        tenant_column(),
        sa.Column("number", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("unit", sa.String(3), server_default=sa.text("'C62'"), nullable=False),
        sa.Column("tax_rate", sa.Numeric(5, 2), server_default=sa.text("19"), nullable=False),
        sa.Column("price_gross", sa.Numeric(14, 4), server_default=sa.text("0"), nullable=False),
        sa.Column("purchase_price_net", sa.Numeric(14, 4)),
        sa.Column(
            "category_id",
            sa.Uuid(),
            sa.ForeignKey("artikel_categories.id", ondelete="SET NULL"),
        ),
        sa.Column("ean", sa.String(14)),
        sa.Column("notes", sa.Text()),
        sa.Column("custom", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("dolibarr_id", sa.Integer()),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("parent_id", sa.Uuid(), sa.ForeignKey("artikel_items.id", ondelete="CASCADE")),
        sa.Column("variant_value_ids", postgresql.ARRAY(sa.Uuid())),
        sa.Column("variant_key", sa.String(400)),
        sa.Column("variant_label", sa.String(200)),
        sa.Column("price_manual", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("kind IN ('product', 'service')", name="ck_artikel_items_kind"),
        sa.CheckConstraint(
            "unit IN ('C62', 'SET', 'PR', 'HUR', 'DAY', 'MTR', 'MTK', 'KGM', 'LTR', 'LS')",
            name="ck_artikel_items_unit",
        ),
        sa.CheckConstraint("tax_rate IN (0, 7, 19)", name="ck_artikel_items_tax_rate"),
        sa.UniqueConstraint("tenant_id", "number", name="uq_artikel_items_number"),
        sa.UniqueConstraint("tenant_id", "dolibarr_id", name="uq_artikel_items_dolibarr_id"),
        sa.UniqueConstraint(
            "tenant_id", "parent_id", "variant_key", name="uq_artikel_items_variant"
        ),
    )
    op.create_index("ix_artikel_items_tenant_name", "artikel_items", ["tenant_id", "name"])
    op.create_index("ix_artikel_items_category_id", "artikel_items", ["category_id"])
    op.create_index("ix_artikel_items_parent_id", "artikel_items", ["parent_id"])

    op.create_table(
        "artikel_price_tiers",
        _id(),
        tenant_column(),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("artikel_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("min_qty", sa.Numeric(12, 3), nullable=False),
        sa.Column("price_gross", sa.Numeric(14, 4), nullable=False),
        sa.UniqueConstraint("tenant_id", "item_id", "min_qty", name="uq_artikel_price_tiers_qty"),
        sa.CheckConstraint("min_qty > 1", name="ck_artikel_price_tiers_min_qty"),
        sa.CheckConstraint("price_gross >= 0", name="ck_artikel_price_tiers_price"),
    )
    op.create_index("ix_artikel_price_tiers_item_id", "artikel_price_tiers", ["item_id"])

    op.create_table(
        "artikel_item_options",
        _id(),
        tenant_column(),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("artikel_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "value_id",
            sa.Uuid(),
            sa.ForeignKey("artikel_attribute_values.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "surcharge_kind", sa.String(10), server_default=sa.text("'amount'"), nullable=False
        ),
        sa.Column("surcharge", sa.Numeric(14, 4), server_default=sa.text("0"), nullable=False),
        sa.UniqueConstraint("tenant_id", "item_id", "value_id", name="uq_artikel_item_options"),
        sa.CheckConstraint(
            "surcharge_kind IN ('amount', 'percent')", name="ck_artikel_item_options_kind"
        ),
    )
    op.create_index("ix_artikel_item_options_item_id", "artikel_item_options", ["item_id"])
    op.create_index("ix_artikel_item_options_value_id", "artikel_item_options", ["value_id"])

    op.create_table(
        "artikel_images",
        _id(),
        tenant_column(),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("artikel_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("content_type", sa.String(50), nullable=False),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_artikel_images_item_id", "artikel_images", ["item_id"])

    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
