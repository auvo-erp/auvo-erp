"""Rechnungskorrektur (Art credit_note) und Verrechnung als Zahlungsart

Revision ID: r003_rechnungskorrektur
Revises: r002_mahnwesen
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "r003_rechnungskorrektur"
down_revision: str | Sequence[str] | None = "r002_mahnwesen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS_OLD = "kind IN ('invoice', 'advance', 'final', 'cancellation')"
KINDS_NEW = "kind IN ('invoice', 'advance', 'final', 'cancellation', 'credit_note')"
METHODS_OLD = "method IN ('transfer', 'cash', 'card', 'paypal', 'other')"
METHODS_NEW = "method IN ('transfer', 'cash', 'card', 'paypal', 'other', 'offset')"


def _checks(kinds: str, methods: str) -> None:
    op.drop_constraint("ck_rechnungen_invoices_kind", "rechnungen_invoices", type_="check")
    op.create_check_constraint("ck_rechnungen_invoices_kind", "rechnungen_invoices", kinds)
    op.drop_constraint("ck_rechnungen_payments_method", "rechnungen_payments", type_="check")
    op.create_check_constraint("ck_rechnungen_payments_method", "rechnungen_payments", methods)


def upgrade() -> None:
    _checks(KINDS_NEW, METHODS_NEW)
    op.add_column(
        "rechnungen_payments",
        sa.Column(
            "related_invoice_id",
            sa.Uuid(),
            sa.ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"),
        ),
    )


def downgrade() -> None:
    op.drop_column("rechnungen_payments", "related_invoice_id")
    _checks(KINDS_OLD, METHODS_OLD)
