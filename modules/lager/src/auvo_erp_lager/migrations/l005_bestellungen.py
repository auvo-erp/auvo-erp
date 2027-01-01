"""Lager: Wareneingang gehört zu einer Bestellung beim Lieferanten (0.72)

Revision ID: l005_bestellungen
Revises: l004_umbuchungen
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "l005_bestellungen"
down_revision: str | Sequence[str] | None = "l004_umbuchungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Bezug ohne Fremdschlüssel (Tabelle eines anderen Moduls), Nummer als Kopie
    op.add_column("lager_receipts", sa.Column("purchase_order_id", sa.Uuid()))
    op.add_column("lager_receipts", sa.Column("purchase_order_number", sa.String(40)))
    op.create_index("ix_lager_receipts_purchase", "lager_receipts", ["purchase_order_id"])


def downgrade() -> None:
    op.drop_index("ix_lager_receipts_purchase", table_name="lager_receipts")
    op.drop_column("lager_receipts", "purchase_order_number")
    op.drop_column("lager_receipts", "purchase_order_id")
