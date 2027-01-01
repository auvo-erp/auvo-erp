"""Herkunft von Zahlungen (z. B. Kontoauszug aus dem Modul Bank)

Revision ID: r005_zahlungsherkunft
Revises: r004_skonto
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "r005_zahlungsherkunft"
down_revision: str | Sequence[str] | None = "r004_skonto"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("rechnungen_payments", sa.Column("source", sa.String(40)))
    op.add_column("rechnungen_payments", sa.Column("source_ref", sa.String(64)))
    op.create_check_constraint(
        "ck_rechnungen_payments_source",
        "rechnungen_payments",
        "(source IS NULL) = (source_ref IS NULL)",
    )
    op.create_index(
        "ix_rechnungen_payments_source", "rechnungen_payments", ["source", "source_ref"]
    )


def downgrade() -> None:
    op.drop_index("ix_rechnungen_payments_source", "rechnungen_payments")
    op.drop_constraint("ck_rechnungen_payments_source", "rechnungen_payments", type_="check")
    op.drop_column("rechnungen_payments", "source_ref")
    op.drop_column("rechnungen_payments", "source")
