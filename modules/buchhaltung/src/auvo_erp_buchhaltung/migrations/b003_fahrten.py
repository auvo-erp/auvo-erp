"""Buchhaltung 0.67: Fahrtenliste

Revision ID: b003_fahrten
Revises: b002_anlagen
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "b003_fahrten"
down_revision: str | Sequence[str] | None = "b002_anlagen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "bh_trips",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("destination", sa.String(200), nullable=False),
        sa.Column("purpose", sa.String(300), nullable=False),
        sa.Column("distance", sa.Numeric(6, 1), nullable=False),
        sa.Column("round_trip", sa.Boolean(), nullable=False),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")),
        sa.Column("created_by", sa.Uuid()),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint("distance > 0", name="ck_bh_trips_distance"),
    )
    op.create_index("ix_bh_trips_day", "bh_trips", ["day"])
    op.create_index("ix_bh_trips_party_id", "bh_trips", ["party_id"])
    enable_rls("bh_trips")


def downgrade() -> None:
    op.drop_table("bh_trips")
