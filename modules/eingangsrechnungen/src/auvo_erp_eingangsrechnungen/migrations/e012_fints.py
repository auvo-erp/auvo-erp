"""Eingangsrechnungen 0.88: Stand einer über FinTS gesendeten Überweisung am Vermerk

Revision ID: e012_fints
Revises: e011_posteingang
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e012_fints"
down_revision: str | Sequence[str] | None = "e011_posteingang"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ei_transfers", sa.Column("order_state", sa.String(10)))
    op.create_check_constraint(
        "ck_ei_transfers_order_state",
        "ei_transfers",
        "order_state IS NULL OR order_state IN ('pending', 'accepted')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_ei_transfers_order_state", "ei_transfers", type_="check")
    op.drop_column("ei_transfers", "order_state")
