"""Artikel: Lieferantenartikel und Datum des Einkaufspreises

Revision ID: a002_lieferantenartikel
Revises: a001_artikel
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "a002_lieferantenartikel"
down_revision: str | Sequence[str] | None = "a001_artikel"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("artikel_items", sa.Column("purchase_price_date", sa.Date()))
    op.create_table(
        "artikel_supplier_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("artikel_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("supplier_number", sa.String(60)),
        sa.Column("last_price_net", sa.Numeric(14, 4)),
        sa.Column("last_price_date", sa.Date()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "tenant_id", "item_id", "party_id", name="uq_artikel_supplier_items_item"
        ),
        sa.UniqueConstraint(
            "tenant_id", "party_id", "supplier_number", name="uq_artikel_supplier_items_number"
        ),
        sa.CheckConstraint("last_price_net >= 0", name="ck_artikel_supplier_items_price"),
    )
    op.create_index("ix_artikel_supplier_items_item_id", "artikel_supplier_items", ["item_id"])
    op.create_index("ix_artikel_supplier_items_party_id", "artikel_supplier_items", ["party_id"])
    enable_rls("artikel_supplier_items")


def downgrade() -> None:
    op.drop_table("artikel_supplier_items")
    op.drop_column("artikel_items", "purchase_price_date")
