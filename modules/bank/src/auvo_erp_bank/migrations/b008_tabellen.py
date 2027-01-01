"""Bank 0.99: Umsatzlisten beliebiger Banken (gemerkte Spalten je Konto), Karten ohne IBAN

Revision ID: b008_tabellen
Revises: b007_sammelauftrag
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b008_tabellen"
down_revision: str | Sequence[str] | None = "b007_sammelauftrag"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

IDENT_OLD = (
    "(kind IN ('bank', 'card') AND iban IS NOT NULL AND email IS NULL) OR "
    "(kind = 'paypal' AND iban IS NULL AND email IS NOT NULL)"
)
IDENT_NEW = (
    "(kind = 'bank' AND iban IS NOT NULL AND email IS NULL) OR "
    "(kind = 'card' AND email IS NULL) OR "
    "(kind = 'paypal' AND iban IS NULL AND email IS NOT NULL)"
)


def _ident(condition: str) -> None:
    op.drop_constraint("ck_bank_accounts_ident", "bank_accounts", type_="check")
    op.create_check_constraint("ck_bank_accounts_ident", "bank_accounts", condition)


def upgrade() -> None:
    op.add_column("bank_accounts", sa.Column("table_format", postgresql.JSONB()))
    _ident(IDENT_NEW)


def downgrade() -> None:
    # scheitert mit Absicht, solange es Karten ohne IBAN gibt: 0.98 kennt sie nicht
    _ident(IDENT_OLD)
    op.drop_column("bank_accounts", "table_format")
