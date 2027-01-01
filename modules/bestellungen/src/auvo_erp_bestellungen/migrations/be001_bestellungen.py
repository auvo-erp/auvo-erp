"""Bestellungen an Lieferanten mit Positionen (0.72)

Revision ID: be001_bestellungen
Revises:
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "be001_bestellungen"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("bestellungen",)
# braucht Kundenstamm und Dateiablage aus dem Kern
depends_on: str | Sequence[str] | None = "0032_datenschutz_fristen"

TABLES = ("bestellungen_orders", "bestellungen_lines")


def _time(name: str, now: bool = False) -> sa.Column:
    kwargs = {"server_default": sa.func.now(), "nullable": False} if now else {}
    return sa.Column(name, sa.DateTime(timezone=True), **kwargs)


def _received(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(12, 3), server_default=sa.text("0"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "bestellungen_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("number", sa.String(40)),
        sa.Column("status", sa.String(20), server_default=sa.text("'draft'"), nullable=False),
        sa.Column(
            "party_id",
            sa.Uuid(),
            sa.ForeignKey("parties.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="SET NULL")),
        sa.Column("order_date", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(20)),
        sa.Column("supplier_reference", sa.String(60)),
        sa.Column("expected_date", sa.Date()),
        sa.Column("show_prices", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("message", sa.Text()),
        sa.Column("notes", sa.Text()),
        sa.Column("total_net", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT")),
        _time("ordered_at"),
        _time("sent_at"),
        _time("closed_at"),
        _time("cancelled_at"),
        sa.Column("reason", sa.Text()),
        sa.Column("created_by", sa.Uuid()),
        _time("created_at", now=True),
        _time("updated_at", now=True),
        sa.UniqueConstraint("tenant_id", "number", name="uq_bestellungen_orders_number"),
        sa.CheckConstraint(
            "status IN ('draft', 'ordered', 'partial', 'received', 'cancelled')",
            name="ck_bestellungen_orders_status",
        ),
        sa.CheckConstraint(
            "channel IN ('webshop', 'mail', 'other')", name="ck_bestellungen_orders_channel"
        ),
    )
    op.create_index(
        "ix_bestellungen_orders_tenant_status", "bestellungen_orders", ["tenant_id", "status"]
    )
    op.create_index("ix_bestellungen_orders_party", "bestellungen_orders", ["party_id"])
    op.create_table(
        "bestellungen_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("bestellungen_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Uuid()),
        sa.Column("item_number", sa.String(40)),
        sa.Column("name", sa.String(400), nullable=False),
        sa.Column("supplier_number", sa.String(60)),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit", sa.String(3), nullable=False),
        sa.Column("price_net", sa.Numeric(14, 4)),
        sa.Column("note", sa.Text()),
        sa.Column("sales_order_id", sa.Uuid()),
        sa.Column("sales_order_number", sa.String(40)),
        _received("received_stock"),
        _received("received_manual"),
        sa.CheckConstraint("quantity > 0", name="ck_bestellungen_lines_quantity"),
        sa.CheckConstraint("price_net >= 0", name="ck_bestellungen_lines_price"),
        sa.CheckConstraint(
            "received_stock >= 0 AND received_manual >= 0", name="ck_bestellungen_lines_received"
        ),
    )
    op.create_index("ix_bestellungen_lines_order", "bestellungen_lines", ["order_id"])
    op.create_index("ix_bestellungen_lines_item", "bestellungen_lines", ["item_id"])
    op.create_index("ix_bestellungen_lines_sales_order", "bestellungen_lines", ["sales_order_id"])
    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
