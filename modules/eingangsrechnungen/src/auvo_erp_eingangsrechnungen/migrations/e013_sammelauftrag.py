"""Eingangsrechnungen 0.95: vorbereitete Überweisungen zu einem Sammelauftrag zusammenfassen

Revision ID: e013_sammelauftrag
Revises: e012_fints
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e013_sammelauftrag"
down_revision: str | Sequence[str] | None = "e012_fints"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ei_transfers", sa.Column("batch_id", sa.Uuid()))
    op.create_index("ix_ei_transfers_batch_id", "ei_transfers", ["batch_id"])


def downgrade() -> None:
    op.drop_index("ix_ei_transfers_batch_id", "ei_transfers")
    op.drop_column("ei_transfers", "batch_id")
