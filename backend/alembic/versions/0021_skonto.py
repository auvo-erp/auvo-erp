"""Kunden: Skonto (Satz und Frist)

Revision ID: 0021_skonto
Revises: 0020_moduleinstellungen
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_skonto"
down_revision: str | Sequence[str] | None = "0020_moduleinstellungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("parties", sa.Column("skonto_percent", sa.Numeric(5, 2)))
    op.add_column("parties", sa.Column("skonto_days", sa.Integer()))
    op.create_check_constraint(
        "ck_parties_skonto",
        "parties",
        "(skonto_percent IS NULL) = (skonto_days IS NULL)"
        " AND (skonto_percent IS NULL OR (skonto_percent > 0 AND skonto_percent < 100))"
        " AND (skonto_days IS NULL OR skonto_days > 0)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_parties_skonto", "parties")
    op.drop_column("parties", "skonto_days")
    op.drop_column("parties", "skonto_percent")
