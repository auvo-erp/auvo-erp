"""Aufträge: Lieferscheine mit Teilmengen, eigener Nummer und Storno

Vorhandene Lieferscheine bleiben ohne Nummer. Daran erkennt das Modul Aufträge, für die weiter
die alte Regel gilt (der Lieferschein steht für den ganzen Auftrag).

Revision ID: o004_teillieferungen
Revises: o003_dateien
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "o004_teillieferungen"
down_revision: str | Sequence[str] | None = "o003_dateien"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("auftraege_orders", sa.Column("rest", sa.String(10)))
    op.create_check_constraint(
        "ck_auftraege_orders_rest", "auftraege_orders", "rest IN ('delivered', 'dropped')"
    )
    op.add_column("auftraege_documents", sa.Column("number", sa.String(50)))
    op.add_column("auftraege_documents", sa.Column("delivery_date", sa.Date()))
    op.add_column("auftraege_documents", sa.Column("cancelled_at", sa.DateTime(timezone=True)))
    op.create_table(
        "auftraege_delivery_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("line_id", sa.Uuid(), sa.ForeignKey("auftraege_lines.id", ondelete="SET NULL")),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit", sa.String(3)),
    )
    op.create_index(
        "ix_auftraege_delivery_lines_document_id", "auftraege_delivery_lines", ["document_id"]
    )
    op.create_index("ix_auftraege_delivery_lines_line_id", "auftraege_delivery_lines", ["line_id"])
    enable_rls("auftraege_delivery_lines")


def downgrade() -> None:
    op.drop_table("auftraege_delivery_lines")
    op.drop_column("auftraege_documents", "cancelled_at")
    op.drop_column("auftraege_documents", "delivery_date")
    op.drop_column("auftraege_documents", "number")
    op.drop_constraint("ck_auftraege_orders_rest", "auftraege_orders")
    op.drop_column("auftraege_orders", "rest")
