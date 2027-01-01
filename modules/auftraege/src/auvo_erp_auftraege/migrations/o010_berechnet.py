"""Aufträge: berechnete Menge je Position für Teilrechnungen (seit 0.100)

Revision ID: o010_berechnet
Revises: o009_steuerfall
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "o010_berechnet"
down_revision: str | Sequence[str] | None = "o009_steuerfall"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "auftraege_lines",
        sa.Column("invoiced", sa.Numeric(12, 3), server_default=sa.text("0"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("auftraege_lines", "invoiced")
