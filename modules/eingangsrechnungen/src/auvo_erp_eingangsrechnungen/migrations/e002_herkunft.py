"""Eingangsrechnungen 0.2: Herkunft des Entwurfs und erkannte Lieferantendaten.

Revision ID: e002_herkunft
Revises: e001_eingangsrechnungen
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e002_herkunft"
down_revision: str | Sequence[str] | None = "e001_eingangsrechnungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nach dem Buchen schützt der Trigger aus e001 auch diese Spalten (nicht in MUTABLE)
    op.add_column("ei_invoices", sa.Column("source", sa.String(40), nullable=True))
    op.add_column("ei_invoices", sa.Column("source_ref", sa.String(300), nullable=True))
    op.add_column(
        "ei_invoices",
        sa.Column("supplier_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ei_invoices", "supplier_data")
    op.drop_column("ei_invoices", "source_ref")
    op.drop_column("ei_invoices", "source")
