"""Artikel: Hersteller (eigene Liste), UVP, Materialeigenschaften und Druckdetails

Revision ID: a006_hersteller_uvp
Revises: a005_produktion_eigenschaften
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "a006_hersteller_uvp"
down_revision: str | Sequence[str] | None = "a005_produktion_eigenschaften"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "artikel_manufacturers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "name", name="uq_artikel_manufacturers_name"),
    )
    enable_rls("artikel_manufacturers")
    op.add_column(
        "artikel_items",
        sa.Column(
            "manufacturer_id",
            sa.Uuid(),
            sa.ForeignKey("artikel_manufacturers.id", ondelete="SET NULL"),
        ),
    )
    op.create_index("ix_artikel_items_manufacturer_id", "artikel_items", ["manufacturer_id"])
    op.add_column("artikel_items", sa.Column("msrp_gross", sa.Numeric(14, 4)))
    op.add_column("artikel_items", sa.Column("material", sa.Text()))
    op.add_column("artikel_items", sa.Column("print_details", sa.Text()))


def downgrade() -> None:
    for name in ("print_details", "material", "msrp_gross"):
        op.drop_column("artikel_items", name)
    op.drop_index("ix_artikel_items_manufacturer_id", table_name="artikel_items")
    op.drop_column("artikel_items", "manufacturer_id")
    op.drop_table("artikel_manufacturers")
