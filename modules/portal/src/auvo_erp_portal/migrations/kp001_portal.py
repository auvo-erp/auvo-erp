"""Kundenportal: Links zu einzelnen Vorgängen

Revision ID: kp001_portal
Revises:
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "kp001_portal"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("portal",)
depends_on: str | Sequence[str] | None = "0034_mfa_sperre"


def upgrade() -> None:
    op.create_table(
        "portal_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("kind", sa.String(50), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("sent_to", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("first_opened_at", sa.DateTime(timezone=True)),
        sa.Column("last_opened_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_portal_links_target", "portal_links", ["tenant_id", "kind", "target_id"])
    op.create_index("ix_portal_links_party_id", "portal_links", ["party_id"])
    enable_rls("portal_links")


def downgrade() -> None:
    op.drop_table("portal_links")
