"""Einstellungen der Module je Mandant

Revision ID: 0020_moduleinstellungen
Revises: 0019_module_je_mandant
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from auvo_erp.migration_utils import enable_rls

revision: str = "0020_moduleinstellungen"
down_revision: str | Sequence[str] | None = "0019_module_je_mandant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "module_settings",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            nullable=False,
        ),
        sa.Column("module_id", sa.String(41), nullable=False),
        sa.Column(
            "values",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_by", sa.Uuid()),
        sa.PrimaryKeyConstraint("tenant_id", "module_id"),
    )
    enable_rls("module_settings")


def downgrade() -> None:
    op.drop_table("module_settings")
