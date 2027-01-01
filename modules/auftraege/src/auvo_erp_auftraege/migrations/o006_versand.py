"""Aufträge: Sendungen je Lieferschein und Versandarten

Revision ID: o006_versand
Revises: o005_druckfreigabe
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "o006_versand"
down_revision: str | Sequence[str] | None = "o005_druckfreigabe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auftraege_shipping_methods",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("carrier", sa.String(40)),
        sa.Column("dimensions", sa.String(80)),
        sa.Column("max_weight", sa.Numeric(7, 3)),
        sa.Column("price", sa.Numeric(8, 2)),
        sa.Column("liability", sa.Numeric(10, 2)),
        sa.Column("tracking_url", sa.String(300)),
        sa.Column("pickup", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
    )
    enable_rls("auftraege_shipping_methods")
    op.create_table(
        "auftraege_shipments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "method_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_shipping_methods.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("method_name", sa.String(80), nullable=False),
        sa.Column("carrier", sa.String(40)),
        sa.Column("pickup", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("shipped_on", sa.Date(), nullable=False),
        sa.Column("tracking_number", sa.String(60)),
        sa.Column("weight", sa.Numeric(7, 3)),
        sa.Column("cost", sa.Numeric(8, 2)),
        sa.Column("note", sa.String(500)),
        sa.Column("label_file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT")),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    for column in ("order_id", "document_id", "method_id", "shipped_on", "tracking_number"):
        op.create_index(f"ix_auftraege_shipments_{column}", "auftraege_shipments", [column])
    enable_rls("auftraege_shipments")


def downgrade() -> None:
    op.drop_table("auftraege_shipments")
    op.drop_table("auftraege_shipping_methods")
