"""Lager: Lagerangaben, Bewegungen (nur anfügbar), Wareneingang, Inventur

Revision ID: l001_lager
Revises:
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "l001_lager"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("lager",)
# braucht Kundenstamm, Dateiablage und Modulverwaltung des Kerns
depends_on: str | Sequence[str] | None = "0026_dashboards"

APP_ROLE = "auvo_app"


def _timestamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), primary_key=True)


def upgrade() -> None:
    op.create_table(
        "lager_stock_items",
        _id(),
        tenant_column(),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("tracked", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("min_stock", sa.Numeric(12, 3)),
        sa.Column("bin", sa.String(60)),
        sa.Column("note", sa.Text()),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.UniqueConstraint("tenant_id", "item_id", name="uq_lager_stock_items_item"),
    )
    enable_rls("lager_stock_items")

    op.create_table(
        "lager_movements",
        _id(),
        tenant_column(),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("movement_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("source", sa.String(40)),
        sa.Column("source_id", sa.Uuid()),
        sa.Column("source_label", sa.String(60)),
        sa.Column("created_by", sa.Uuid()),
        _timestamp("created_at"),
        sa.CheckConstraint(
            "kind IN ('receipt', 'issue', 'correction', 'inventory')",
            name="ck_lager_movements_kind",
        ),
        sa.CheckConstraint("quantity <> 0", name="ck_lager_movements_quantity"),
    )
    op.create_index("ix_lager_movements_item", "lager_movements", ["tenant_id", "item_id"])
    enable_rls("lager_movements")
    # Bewegungen sind nur anfügbar: die Laufzeitrolle darf weder ändern noch löschen
    # (Aufräumen nach Fristen später als Eigentümerin über `auvo-erp purge`)
    op.execute(
        f"""
DO $do$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
    REVOKE UPDATE, DELETE, TRUNCATE ON lager_movements FROM {APP_ROLE};
  END IF;
END
$do$;
"""
    )

    op.create_table(
        "lager_receipts",
        _id(),
        tenant_column(),
        sa.Column("number", sa.String(40)),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="RESTRICT")),
        sa.Column("receipt_date", sa.Date(), nullable=False),
        sa.Column("delivery_note", sa.String(60)),
        sa.Column("note", sa.Text()),
        sa.Column("file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT")),
        sa.Column("file_name", sa.String(200)),
        sa.Column("file_sha256", sa.String(64)),
        sa.Column("booked_at", sa.DateTime(timezone=True)),
        sa.Column("booked_by", sa.Uuid()),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_by", sa.Uuid()),
        sa.Column("cancel_reason", sa.Text()),
        sa.Column("created_by", sa.Uuid()),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint(
            "status IN ('draft', 'booked', 'cancelled')", name="ck_lager_receipts_status"
        ),
        sa.UniqueConstraint("tenant_id", "number", name="uq_lager_receipts_number"),
    )
    enable_rls("lager_receipts")

    op.create_table(
        "lager_receipt_lines",
        _id(),
        tenant_column(),
        sa.Column(
            "receipt_id",
            sa.Uuid(),
            sa.ForeignKey("lager_receipts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("item_number", sa.String(40), nullable=False),
        sa.Column("item_name", sa.String(400), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("note", sa.Text()),
        sa.CheckConstraint("quantity > 0", name="ck_lager_receipt_lines_quantity"),
    )
    op.create_index("ix_lager_receipt_lines_receipt_id", "lager_receipt_lines", ["receipt_id"])
    enable_rls("lager_receipt_lines")

    op.create_table(
        "lager_inventories",
        _id(),
        tenant_column(),
        sa.Column("status", sa.String(20), server_default="open", nullable=False),
        sa.Column("category_id", sa.Uuid()),
        sa.Column("category_name", sa.String(200)),
        sa.Column("count_date", sa.Date(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("started_by", sa.Uuid()),
        _timestamp("started_at"),
        sa.Column("closed_by", sa.Uuid()),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('open', 'closed')", name="ck_lager_inventories_status"),
    )
    op.create_index(
        "uq_lager_inventories_open",
        "lager_inventories",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    enable_rls("lager_inventories")

    op.create_table(
        "lager_inventory_lines",
        _id(),
        tenant_column(),
        sa.Column(
            "inventory_id",
            sa.Uuid(),
            sa.ForeignKey("lager_inventories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("item_number", sa.String(40), nullable=False),
        sa.Column("item_name", sa.String(400), nullable=False),
        sa.Column("bin", sa.String(60)),
        sa.Column("expected", sa.Numeric(12, 3), nullable=False),
        sa.Column("counted", sa.Numeric(12, 3)),
        sa.Column("counted_by", sa.Uuid()),
        sa.Column("counted_at", sa.DateTime(timezone=True)),
        sa.Column("booked", sa.Numeric(12, 3)),
        sa.UniqueConstraint("inventory_id", "item_id", name="uq_lager_inventory_lines_item"),
    )
    enable_rls("lager_inventory_lines")


def downgrade() -> None:
    op.drop_table("lager_inventory_lines")
    op.drop_table("lager_inventories")
    op.drop_table("lager_receipt_lines")
    op.drop_table("lager_receipts")
    op.drop_table("lager_movements")
    op.drop_table("lager_stock_items")
