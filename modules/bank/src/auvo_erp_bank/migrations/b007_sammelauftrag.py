"""Bank 0.95: Sammelüberweisung über FinTS (Kennung des Sammelauftrags je Überweisung)

Revision ID: b007_sammelauftrag
Revises: b006_ueberweisungen
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b007_sammelauftrag"
down_revision: str | Sequence[str] | None = "b006_ueberweisungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("bank_transfers", sa.Column("batch_id", sa.Uuid()))


def downgrade() -> None:
    op.drop_column("bank_transfers", "batch_id")
