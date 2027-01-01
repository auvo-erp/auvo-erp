"""Beispielmodul: Tabelle beispiel_notes mit Mandant und RLS

Revision ID: b001_notizen
Revises:
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "b001_notizen"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("beispiel",)
# braucht die Mandanten-Tabelle und auvo_current_tenant() aus dem Kern
depends_on: str | Sequence[str] | None = "0003_mandanten"


def upgrade() -> None:
    op.create_table(
        "beispiel_notes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id"), nullable=False),
        sa.Column("text", sa.String(200), nullable=False),
    )
    enable_rls("beispiel_notes")


def downgrade() -> None:
    op.drop_table("beispiel_notes")
