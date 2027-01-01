"""Dashboards je Benutzer und Vorlagen je Rolle

Revision ID: 0026_dashboards
Revises: 0025_persoenliche_einstellungen
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "0026_dashboards"
down_revision: str | Sequence[str] | None = "0025_persoenliche_einstellungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dashboards",
        tenant_column(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("role_id", sa.Uuid(), sa.ForeignKey("roles.id", ondelete="CASCADE")),
        sa.Column("items", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_by", sa.Uuid()),
        sa.CheckConstraint("(user_id IS NULL) <> (role_id IS NULL)", name="ck_dashboards_owner"),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_dashboards_user"),
        sa.UniqueConstraint("tenant_id", "role_id", name="uq_dashboards_role"),
    )
    enable_rls("dashboards")


def downgrade() -> None:
    op.drop_table("dashboards")
