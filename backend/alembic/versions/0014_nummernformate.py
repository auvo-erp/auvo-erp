"""Nummernkreise mit Format (z. B. R{jahr}{nr:05}) und Zeitpunkt der ersten Vergabe

Revision ID: 0014_nummernformate
Revises: 0013_audit_anfuegen
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_nummernformate"
down_revision: str | Sequence[str] | None = "0013_audit_anfuegen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "number_ranges",
        sa.Column("format", sa.String(50), nullable=False, server_default="{nr}"),
    )
    op.add_column("number_ranges", sa.Column("last_issued_at", sa.DateTime(timezone=True)))
    # Bestehende Kundennummern sind schon vergeben, wenn der Zähler über dem Start steht
    op.execute(
        "UPDATE number_ranges SET last_issued_at = now() WHERE key = 'party' AND next_value > 10001"
    )


def downgrade() -> None:
    op.drop_column("number_ranges", "last_issued_at")
    op.drop_column("number_ranges", "format")
