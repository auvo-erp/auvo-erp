"""Kunden, die die Umsatzsteuer selbst schulden (§ 13b UStG), als Vorgabe für Belege (seit 0.96)

Revision ID: 0036_steuerschuld_kunde
Revises: 0035_import_zuordnung
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036_steuerschuld_kunde"
down_revision: str | Sequence[str] | None = "0035_import_zuordnung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "parties",
        sa.Column("reverse_charge", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("parties", "reverse_charge")
