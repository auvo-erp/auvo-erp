"""Lager: Wareneingang mit Eingangsrechnung verknüpfen

Revision ID: l003_eingangsrechnungen
Revises: l002_auftraege
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "l003_eingangsrechnungen"
down_revision: str | Sequence[str] | None = "l002_auftraege"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Bezug ohne Fremdschlüssel (Tabelle eines anderen Moduls), Nummer als Kopie
    op.add_column("lager_receipts", sa.Column("invoice_id", sa.Uuid()))
    op.add_column("lager_receipts", sa.Column("invoice_number", sa.String(40)))
    op.create_index("ix_lager_receipts_invoice", "lager_receipts", ["invoice_id"])


def downgrade() -> None:
    op.drop_index("ix_lager_receipts_invoice", table_name="lager_receipts")
    op.drop_column("lager_receipts", "invoice_number")
    op.drop_column("lager_receipts", "invoice_id")
