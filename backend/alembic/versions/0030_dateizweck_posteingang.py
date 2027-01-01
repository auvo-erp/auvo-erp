"""Dateiablage: Zweck "incoming_mail" für empfangene Mails (Posteingang, seit 0.46)

Revision ID: 0030_dateizweck_posteingang
Revises: 0029_dashboards_je_bereich
Create Date: 2026-12-15
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0030_dateizweck_posteingang"
down_revision: str | Sequence[str] | None = "0029_dashboards_je_bereich"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = "purpose IN ('mail_attachment', 'document', 'template', 'logo', 'image', 'letter')"
_NEW = _OLD[:-1] + ", 'incoming_mail')"


def upgrade() -> None:
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint("ck_files_purpose", "files", _NEW)


def downgrade() -> None:
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint("ck_files_purpose", "files", _OLD)
