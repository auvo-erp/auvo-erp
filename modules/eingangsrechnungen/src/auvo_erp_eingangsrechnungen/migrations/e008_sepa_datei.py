"""Eingangsrechnungen 0.57: SEPA-Datei (pain.001) aus vorbereiteten Überweisungen.

Revision ID: e008_sepa_datei
Revises: e007_ueberweisungen
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e008_sepa_datei"
down_revision: str | Sequence[str] | None = "e007_ueberweisungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ei_transfers", sa.Column("sepa_msg_id", sa.String(35)))
    op.add_column("ei_transfers", sa.Column("execution_date", sa.Date()))
    op.create_index("ix_ei_transfers_sepa_msg_id", "ei_transfers", ["sepa_msg_id"])


def downgrade() -> None:
    op.drop_index("ix_ei_transfers_sepa_msg_id", "ei_transfers")
    op.drop_column("ei_transfers", "execution_date")
    op.drop_column("ei_transfers", "sepa_msg_id")
