"""Dateiablage: Zweck "image" für Bilder aus Modulen (z. B. Artikelbilder)

Revision ID: 0017_modulfelder_bilder
Revises: 0016_belege
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017_modulfelder_bilder"
down_revision: str | Sequence[str] | None = "0016_belege"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = "purpose IN ('mail_attachment', 'document', 'template', 'logo')"
_NEW = "purpose IN ('mail_attachment', 'document', 'template', 'logo', 'image')"


def upgrade() -> None:
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint("ck_files_purpose", "files", _NEW)


def downgrade() -> None:
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint("ck_files_purpose", "files", _OLD)
