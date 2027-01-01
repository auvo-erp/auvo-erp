"""Persönliche Einstellungen je Benutzer und Mandant (Favoriten der Navigation)

Revision ID: 0025_persoenliche_einstellungen
Revises: 0024_modul_aufgaben
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from auvo_erp.migration_utils import enable_rls

revision: str = "0025_persoenliche_einstellungen"
down_revision: str | Sequence[str] | None = "0024_modul_aufgaben"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_preferences",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("value", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("tenant_id", "user_id", "key"),
    )
    enable_rls("user_preferences")


def downgrade() -> None:
    op.drop_table("user_preferences")
