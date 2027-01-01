"""Teilrechnungen (seit 0.100): Bezug auf die Position des Auftrags und ihre Lieferscheine

Revision ID: r012_teilrechnungen
Revises: r011_nachweise
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "r012_teilrechnungen"
down_revision: str | Sequence[str] | None = "r011_nachweise"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "rechnungen_invoices",
        sa.Column("partial", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("rechnungen_lines", sa.Column("order_line_id", sa.UUID()))
    op.add_column("rechnungen_lines", sa.Column("deliveries", postgresql.JSONB()))


def downgrade() -> None:
    op.drop_column("rechnungen_lines", "deliveries")
    op.drop_column("rechnungen_lines", "order_line_id")
    op.drop_column("rechnungen_invoices", "partial")
