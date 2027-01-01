"""Bank 0.63: Umsätze über FinTS abrufen (Adresse, BLZ, verschlüsselter Zugang je Bankkonto)

Die PIN wird nicht gespeichert.

Revision ID: b005_fints
Revises: b004_karte
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b005_fints"
down_revision: str | Sequence[str] | None = "b004_karte"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("bank_accounts", sa.Column("fints_blz", sa.String(8)))
    op.add_column("bank_accounts", sa.Column("fints_url", sa.String(200)))
    op.add_column("bank_accounts", sa.Column("fints_access", sa.Text()))
    op.add_column("bank_accounts", sa.Column("fints_state", sa.Text()))
    op.create_check_constraint(
        "ck_bank_accounts_fints",
        "bank_accounts",
        "(fints_url IS NULL AND fints_blz IS NULL AND fints_access IS NULL "
        "AND fints_state IS NULL) OR (kind = 'bank' AND fints_url IS NOT NULL "
        "AND fints_blz IS NOT NULL AND fints_access IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_bank_accounts_fints", "bank_accounts", type_="check")
    for column in ("fints_state", "fints_access", "fints_url", "fints_blz"):
        op.drop_column("bank_accounts", column)
