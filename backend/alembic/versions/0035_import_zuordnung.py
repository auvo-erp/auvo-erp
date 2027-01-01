"""Import aus CSV und Excel: gemerkte Spaltenzuordnung (seit 0.92)

Revision ID: 0035_import_zuordnung
Revises: 0034_mfa_sperre
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "0035_import_zuordnung"
down_revision: str | Sequence[str] | None = "0034_mfa_sperre"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "import_mappings",
        tenant_column(),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("columns", JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("options", JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("tenant_id", "key"),
    )
    enable_rls("import_mappings")


def downgrade() -> None:
    op.drop_table("import_mappings")
