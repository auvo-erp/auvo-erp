"""Artikel 0.4: Einkaufskonto (Modul Konten)

Revision ID: a003_einkaufskonto
Revises: a002_lieferantenartikel
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a003_einkaufskonto"
down_revision: str | Sequence[str] | None = "a002_lieferantenartikel"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("artikel_items", sa.Column("purchase_account", sa.String(8)))


def downgrade() -> None:
    op.drop_column("artikel_items", "purchase_account")
