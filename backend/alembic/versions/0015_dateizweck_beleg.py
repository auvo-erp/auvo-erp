"""Dateiablage: Zweck "document" für Belege der Module (PDF zu Angebot, Rechnung …)

Revision ID: 0015_dateizweck_beleg
Revises: 0014_nummernformate
Create Date: 2026-12-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015_dateizweck_beleg"
down_revision: str | Sequence[str] | None = "0014_nummernformate"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint(
        "ck_files_purpose", "files", "purpose IN ('mail_attachment', 'document')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint("ck_files_purpose", "files", "purpose IN ('mail_attachment')")
