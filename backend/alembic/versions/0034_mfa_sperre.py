"""Zwei-Faktor: falsche Codes je Konto zählen und sperren (seit 0.78.1)

Revision ID: 0034_mfa_sperre
Revises: 0033_offene_enden
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034_mfa_sperre"
down_revision: str | Sequence[str] | None = "0033_offene_enden"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_mfa", sa.Column("failures", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("user_mfa", sa.Column("locked_until", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("user_mfa", "locked_until")
    op.drop_column("user_mfa", "failures")
