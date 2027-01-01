"""Prüfungen der USt-IdNr. beim Bundeszentralamt für Steuern (seit 0.98)

Revision ID: 0037_ustid_pruefung
Revises: 0036_steuerschuld_kunde
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "0037_ustid_pruefung"
down_revision: str | Sequence[str] | None = "0036_steuerschuld_kunde"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "party_vat_checks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("vat_id", sa.String(20), nullable=False),
        sa.Column("own_vat_id", sa.String(20), nullable=False),
        sa.Column("valid", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("message", sa.String(300), nullable=False),
        sa.Column("company_name", sa.String(200)),
        sa.Column("street", sa.String(200)),
        sa.Column("postal_code", sa.String(20)),
        sa.Column("city", sa.String(100)),
        sa.Column("name_result", sa.String(1)),
        sa.Column("street_result", sa.String(1)),
        sa.Column("postal_code_result", sa.String(1)),
        sa.Column("city_result", sa.String(1)),
        sa.Column("reference", sa.String(100)),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "checked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_party_vat_checks_party_id", "party_vat_checks", ["party_id"])
    enable_rls("party_vat_checks")


def downgrade() -> None:
    op.drop_table("party_vat_checks")
