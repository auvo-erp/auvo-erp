"""Kunden: E-Mail-Adresse für Rechnungen

Revision ID: 0023_rechnungs_email
Revises: 0022_kundenakte
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_rechnungs_email"
down_revision: str | Sequence[str] | None = "0022_kundenakte"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("parties", sa.Column("invoice_email", sa.String(254)))


def downgrade() -> None:
    op.drop_column("parties", "invoice_email")
