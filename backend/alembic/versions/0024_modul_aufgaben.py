"""Hintergrundaufgaben der Module: letzter Lauf je Mandant

Revision ID: 0024_modul_aufgaben
Revises: 0023_rechnungs_email
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from auvo_erp.migration_utils import enable_rls

revision: str = "0024_modul_aufgaben"
down_revision: str | Sequence[str] | None = "0023_rechnungs_email"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "module_jobs",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            nullable=False,
        ),
        sa.Column("job_key", sa.String(100), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("result", sa.Integer()),
        sa.Column("error", sa.Text()),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("tenant_id", "job_key"),
    )
    enable_rls("module_jobs")


def downgrade() -> None:
    op.drop_table("module_jobs")
