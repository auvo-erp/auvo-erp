"""Offene Enden: Einträge ausblenden („Passt so“, seit 0.78)

Revision ID: 0033_offene_enden
Revises: 0032_datenschutz_fristen
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "0033_offene_enden"
down_revision: str | Sequence[str] | None = "0032_datenschutz_fristen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "hidden_open_ends",
        tenant_column(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("rule", sa.String(100), nullable=False),
        sa.Column("doc_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(200)),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "rule", "doc_id", name="uq_hidden_open_ends"),
    )
    enable_rls("hidden_open_ends")


def downgrade() -> None:
    op.drop_table("hidden_open_ends")
