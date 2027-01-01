"""Ersatzmodul: Tabelle ersatz_notes, übernommen aus beispiel_notes oder neu

Revision ID: e001_notizen
Revises:
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from auvo_erp.migration_utils import adopt_table, enable_rls, tenant_column

revision: str = "e001_notizen"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("ersatz",)
depends_on: str | Sequence[str] | None = "0003_mandanten"


def upgrade() -> None:
    if adopt_table("beispiel_notes", "ersatz_notes"):
        return
    op.create_table(
        "ersatz_notes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id"), nullable=False),
        sa.Column("text", sa.String(200), nullable=False),
    )
    enable_rls("ersatz_notes")


def downgrade() -> None:
    op.drop_table("ersatz_notes")
