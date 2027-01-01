"""Eingangsrechnungen 0.4: Artikelzuordnung der Positionen und gelernte Zuordnungen je Lieferant.

Revision ID: e003_artikelzuordnung
Revises: e002_herkunft
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "e003_artikelzuordnung"
down_revision: str | Sequence[str] | None = "e002_herkunft"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Positionen gebuchter Belege schützt der Trigger aus e001; neue Spalten bleiben dort leer
    op.add_column("ei_lines", sa.Column("gtin", sa.String(14)))
    op.add_column("ei_lines", sa.Column("item_id", sa.Uuid()))
    op.add_column(
        "ei_lines",
        sa.Column("no_item", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("ei_lines", sa.Column("item_source", sa.String(10)))
    op.create_check_constraint(
        "ck_ei_lines_item_source",
        "ei_lines",
        "item_source IN ('manual', 'number', 'ean', 'learned')",
    )
    op.create_check_constraint(
        "ck_ei_lines_no_item", "ei_lines", "NOT (no_item AND item_id IS NOT NULL)"
    )

    op.create_table(
        "ei_item_rules",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("key", sa.String(300), nullable=False),
        sa.Column("item_id", sa.Uuid()),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "party_id", "key", name="uq_ei_item_rules_key"),
    )
    op.create_index("ix_ei_item_rules_party_id", "ei_item_rules", ["party_id"])
    enable_rls("ei_item_rules")


def downgrade() -> None:
    op.drop_table("ei_item_rules")
    op.drop_constraint("ck_ei_lines_no_item", "ei_lines")
    op.drop_constraint("ck_ei_lines_item_source", "ei_lines")
    for column in ("item_source", "no_item", "item_id", "gtin"):
        op.drop_column("ei_lines", column)
