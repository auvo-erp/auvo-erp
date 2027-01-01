"""Eingangsrechnungen 0.66: Kleinbelege. `paid_with` nennt, womit ein Kassenbon schon bezahlt ist
(leer = normale Rechnung); nach dem Buchen schützt der Trigger auch diese Spalte.

Revision ID: e009_kleinbelege
Revises: e008_sepa_datei
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e009_kleinbelege"
down_revision: str | Sequence[str] | None = "e008_sepa_datei"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ei_invoices", sa.Column("paid_with", sa.String(20), nullable=True))
    op.create_check_constraint(
        "ck_ei_invoices_paid_with",
        "ei_invoices",
        "paid_with IS NULL OR paid_with IN ('cash', 'card', 'paypal')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_ei_invoices_paid_with", "ei_invoices", type_="check")
    op.drop_column("ei_invoices", "paid_with")
