"""Kunden und Ansprechpartner: Dolibarr-ID für wiederholbare Importe

Revision ID: 0018_import_dolibarr_id
Revises: 0017_modulfelder_bilder
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_import_dolibarr_id"
down_revision: str | Sequence[str] | None = "0017_modulfelder_bilder"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("parties", "contacts"):
        op.add_column(table, sa.Column("dolibarr_id", sa.Integer()))
        op.create_unique_constraint(f"uq_{table}_dolibarr_id", table, ["tenant_id", "dolibarr_id"])


def downgrade() -> None:
    for table in ("parties", "contacts"):
        op.drop_constraint(f"uq_{table}_dolibarr_id", table, type_="unique")
        op.drop_column(table, "dolibarr_id")
