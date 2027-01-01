"""Modul ersetzt Modul: module_installs.replaced_by

Revision ID: 0027_modul_ersetzt
Revises: 0026_dashboards
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_modul_ersetzt"
down_revision: str | Sequence[str] | None = "0026_dashboards"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("module_installs", sa.Column("replaced_by", sa.String(41), nullable=True))


def downgrade() -> None:
    op.drop_column("module_installs", "replaced_by")
