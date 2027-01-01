"""Lager: Aufträge (Stand je Auftrag für Abgang und Reservierung)

Revision ID: l002_auftraege
Revises: l001_lager
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "l002_auftraege"
down_revision: str | Sequence[str] | None = "l001_lager"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lager_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("order_number", sa.String(40)),
        sa.Column("exempt", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "order_id", name="uq_lager_orders_order"),
    )
    enable_rls("lager_orders")


def downgrade() -> None:
    op.drop_table("lager_orders")
