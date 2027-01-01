"""Märkte: Varianten eines Artikels als ein Produkt in PayPal POS

Revision ID: mk004_varianten
Revises: mk003_abschluss
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "mk004_varianten"
down_revision: str | Sequence[str] | None = "mk003_abschluss"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "maerkte_groups",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("parent_item_id", sa.Uuid(), nullable=False),
        sa.Column("product_uuid", sa.String(36), nullable=False),
        sa.Column("pushed", sa.Text()),
        sa.Column("pushed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "parent_item_id", name="uq_maerkte_groups_parent"),
    )
    op.create_table(
        "maerkte_group_variants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "group_id",
            sa.Uuid(),
            sa.ForeignKey("maerkte_groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("variant_uuid", sa.String(36), nullable=False),
        sa.UniqueConstraint("tenant_id", "item_id", name="uq_maerkte_group_variants_item"),
        sa.UniqueConstraint("tenant_id", "variant_uuid", name="uq_maerkte_group_variants_variant"),
    )
    op.create_index("ix_maerkte_group_variants_group_id", "maerkte_group_variants", ["group_id"])
    enable_rls("maerkte_groups")
    enable_rls("maerkte_group_variants")


def downgrade() -> None:
    op.drop_table("maerkte_group_variants")
    op.drop_table("maerkte_groups")
