"""Angebote: Online-Annahme über das Kundenportal, „individuell angefertigt“ je Position

Revision ID: g004_online_annahme
Revises: g003_ohne_artikelbeschreibung
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "g004_online_annahme"
down_revision: str | Sequence[str] | None = "g003_ohne_artikelbeschreibung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "angebote_lines",
        sa.Column("custom_made", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_table(
        "angebote_online",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "quote_id",
            sa.Uuid(),
            sa.ForeignKey("angebote_quotes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sent_to", sa.Text(), nullable=False),
        sa.Column("notify_email", sa.String(254)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_angebote_online_quote_id", "angebote_online", ["quote_id"])
    enable_rls("angebote_online")
    op.create_table(
        "angebote_answers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "quote_id",
            sa.Uuid(),
            sa.ForeignKey("angebote_quotes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("consumer", sa.Boolean(), nullable=False),
        sa.Column("total_gross", sa.Numeric(14, 2), nullable=False),
        sa.Column("documents", JSONB(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('accepted', 'declined')", name="ck_angebote_answers_status"),
    )
    op.create_index("ix_angebote_answers_quote_id", "angebote_answers", ["quote_id"])
    enable_rls("angebote_answers")


def downgrade() -> None:
    op.drop_table("angebote_answers")
    op.drop_table("angebote_online")
    op.drop_column("angebote_lines", "custom_made")
