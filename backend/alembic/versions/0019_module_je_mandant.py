"""Module je Mandant aktivieren, installierte Module je Server

Revision ID: 0019_module_je_mandant
Revises: 0018_import_dolibarr_id
Create Date: 2026-12-06

Welche Module bisher liefen, trägt `auvo-erp migrate` nach dieser Migration für alle
Mandanten als aktiv ein (`migrations.sync_modules`); die Migration selbst kennt die
installierten Module nicht.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from auvo_erp.migration_utils import enable_rls

revision: str = "0019_module_je_mandant"
down_revision: str | Sequence[str] | None = "0018_import_dolibarr_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tenant_modules",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            nullable=False,
        ),
        sa.Column("module_id", sa.String(41), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column(
            "changed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("changed_by", sa.Uuid()),
        sa.PrimaryKeyConstraint("tenant_id", "module_id"),
    )
    enable_rls("tenant_modules")
    op.create_table(
        "module_installs",
        sa.Column("module_id", sa.String(41), primary_key=True),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column(
            "installed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "revisions", sa.ARRAY(sa.String(64)), server_default=sa.text("'{}'"), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("module_installs")
    op.drop_table("tenant_modules")
