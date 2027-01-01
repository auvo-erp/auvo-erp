"""Angebote ohne Umsatzsteuer: Steuerfall je Beleg, Ware oder Leistung je Position (seit 0.96)

Revision ID: g005_steuerfall
Revises: g004_online_annahme
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "g005_steuerfall"
down_revision: str | Sequence[str] | None = "g004_online_annahme"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("angebote_quotes", sa.Column("tax_case", sa.String(20)))
    op.add_column("angebote_quotes", sa.Column("tax_reason", sa.String(200)))
    op.create_check_constraint(
        "ck_angebote_quotes_tax_case",
        "angebote_quotes",
        "tax_case IN ('eu', 'export', 'reverse', 'exempt')",
    )
    op.add_column(
        "angebote_lines",
        sa.Column("is_service", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("angebote_lines", "is_service")
    op.drop_constraint("ck_angebote_quotes_tax_case", "angebote_quotes", type_="check")
    op.drop_column("angebote_quotes", "tax_reason")
    op.drop_column("angebote_quotes", "tax_case")
