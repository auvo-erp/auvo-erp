"""Skonto an Rechnungen, Ausbuchung von Restbeträgen (Skonto, Forderungsausfall, Sonstiges)

Revision ID: r004_skonto
Revises: r003_rechnungskorrektur
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "r004_skonto"
down_revision: str | Sequence[str] | None = "r003_rechnungskorrektur"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = "0021_skonto"

METHODS_OLD = "method IN ('transfer', 'cash', 'card', 'paypal', 'other', 'offset')"
METHODS_NEW = (
    "method IN ('transfer', 'cash', 'card', 'paypal', 'other', 'offset', "
    "'skonto', 'bad_debt', 'write_off')"
)
SKONTO = (
    "(skonto_percent IS NULL) = (skonto_days IS NULL)"
    " AND (skonto_percent IS NULL OR (skonto_percent > 0 AND skonto_percent < 100))"
    " AND (skonto_days IS NULL OR skonto_days > 0)"
)


def _methods(methods: str) -> None:
    op.drop_constraint("ck_rechnungen_payments_method", "rechnungen_payments", type_="check")
    op.create_check_constraint("ck_rechnungen_payments_method", "rechnungen_payments", methods)


def upgrade() -> None:
    _methods(METHODS_NEW)
    # neue Spalten sind nicht in der Liste der änderbaren Spalten des GoBD-Triggers, also
    # nach dem Festschreiben gesperrt
    op.add_column("rechnungen_invoices", sa.Column("skonto_percent", sa.Numeric(5, 2)))
    op.add_column("rechnungen_invoices", sa.Column("skonto_days", sa.Integer()))
    op.create_check_constraint("ck_rechnungen_invoices_skonto", "rechnungen_invoices", SKONTO)


def downgrade() -> None:
    op.drop_constraint("ck_rechnungen_invoices_skonto", "rechnungen_invoices", type_="check")
    op.drop_column("rechnungen_invoices", "skonto_days")
    op.drop_column("rechnungen_invoices", "skonto_percent")
    _methods(METHODS_OLD)
