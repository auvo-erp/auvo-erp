"""Buchhaltung 0.64: Anlagenverzeichnis

Revision ID: b002_anlagen
Revises: b001_buchhaltung
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "b002_anlagen"
down_revision: str | Sequence[str] | None = "b001_buchhaltung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "bh_assets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("asset_group", sa.String(20), nullable=False),
        sa.Column("acquired_on", sa.Date(), nullable=False),
        sa.Column("contributed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("cost", sa.Numeric(14, 2), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("life_years", sa.Integer()),
        sa.Column("opening_year", sa.Integer()),
        sa.Column("opening_value", sa.Numeric(14, 2)),
        sa.Column("special", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("disposed_on", sa.Date()),
        sa.Column("disposal", sa.String(20)),
        sa.Column("invoice_id", sa.Uuid()),
        sa.Column("supplier", sa.String(200)),
        sa.Column("serial_number", sa.String(100)),
        sa.Column("note", sa.Text()),
        _timestamp("created_at"),
        _timestamp("updated_at"),
    )
    enable_rls("bh_assets")


def downgrade() -> None:
    op.drop_table("bh_assets")
