"""Buchhaltung 0.98: Zusammenfassende Meldung

Revision ID: b006_zusammenfassende_meldung
Revises: b005_voranmeldung
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "b006_zusammenfassende_meldung"
down_revision: str | Sequence[str] | None = "b005_voranmeldung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bh_ec_filings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("period", sa.Integer(), nullable=False),
        sa.Column("corrected", sa.Boolean(), nullable=False),
        sa.Column("values", postgresql.JSONB(), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_bh_ec_filings_period", "bh_ec_filings", ["tenant_id", "year", "period"])
    enable_rls("bh_ec_filings")


def downgrade() -> None:
    op.drop_table("bh_ec_filings")
