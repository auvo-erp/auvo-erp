"""Posteingang: Signatur je Benutzer am Postfach-Konto

Revision ID: p002_signatur
Revises: p001_posteingang
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "p002_signatur"
down_revision: str | Sequence[str] | None = "p001_posteingang"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("posteingang_accounts", sa.Column("signature", sa.Text()))


def downgrade() -> None:
    op.drop_column("posteingang_accounts", "signature")
