"""Buchhaltung 0.69: Jahresabschluss-Check

Revision ID: b004_jahresabschluss
Revises: b003_fahrten
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "b004_jahresabschluss"
down_revision: str | Sequence[str] | None = "b003_fahrten"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bh_year_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(20), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True)),
        sa.Column("data", postgresql.JSONB()),
        sa.UniqueConstraint("tenant_id", "year", "key", name="uq_bh_year_items_key"),
    )
    enable_rls("bh_year_items")
    op.add_column("bh_eur_manual_values", sa.Column("helper", sa.String(20)))


def downgrade() -> None:
    op.drop_column("bh_eur_manual_values", "helper")
    op.drop_table("bh_year_items")
