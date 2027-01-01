"""Aufträge: Aufträge mit Positionen, gespeicherte Belege, Textbausteine

Revision ID: o001_auftraege
Revises:
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "o001_auftraege"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("auftraege",)
# braucht Kundenstamm, Dateiablage und Belege aus dem Kern
depends_on: str | Sequence[str] | None = "0017_modulfelder_bilder"

TABLES = ("auftraege_orders", "auftraege_lines", "auftraege_documents", "auftraege_texts")


def _money(name: str, scale: int = 2, nullable: bool = False) -> sa.Column:
    kwargs = {} if nullable else {"server_default": sa.text("0"), "nullable": False}
    return sa.Column(name, sa.Numeric(14, scale), **kwargs)


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "auftraege_orders",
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
        sa.Column("delivery_address", sa.Text()),
        sa.Column("order_date", sa.Date(), server_default=sa.text("CURRENT_DATE"), nullable=False),
        sa.Column("delivery_date", sa.Date()),
        sa.Column("customer_reference", sa.String(100)),
        sa.Column("subject", sa.String(200)),
        sa.Column("intro", sa.Text()),
        sa.Column("closing", sa.Text()),
        sa.Column(
            "discount_percent", sa.Numeric(5, 2), server_default=sa.text("0"), nullable=False
        ),
        _money("total_gross"),
        _money("total_net"),
        _money("total_vat"),
        sa.Column("small_business", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("custom", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("quote_id", sa.Uuid()),
        sa.Column("quote_number", sa.String(40)),
        sa.Column("invoiced_at", sa.DateTime(timezone=True)),
        sa.Column("dolibarr_id", sa.Integer()),
        sa.Column("created_by", sa.Uuid()),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("done_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        _created_at(),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'confirmed', 'in_progress', 'done', 'cancelled')",
            name="ck_auftraege_orders_status",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_auftraege_orders_discount",
        ),
        sa.UniqueConstraint("tenant_id", "number", name="uq_auftraege_orders_number"),
        sa.UniqueConstraint("tenant_id", "dolibarr_id", name="uq_auftraege_orders_dolibarr_id"),
    )
    op.create_index(
        "ix_auftraege_orders_tenant_status", "auftraege_orders", ["tenant_id", "status"]
    )
    op.create_index("ix_auftraege_orders_party_id", "auftraege_orders", ["party_id"])
    op.create_index("ix_auftraege_orders_delivery_date", "auftraege_orders", ["delivery_date"])
    op.create_index("ix_auftraege_orders_quote_id", "auftraege_orders", ["quote_id"])

    op.create_table(
        "auftraege_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("item_id", sa.Uuid()),
        sa.Column("item_number", sa.String(40)),
        sa.Column("name", sa.String(200)),
        sa.Column("description", sa.Text()),
        sa.Column("quantity", sa.Numeric(12, 3), server_default=sa.text("0"), nullable=False),
        sa.Column("unit", sa.String(3)),
        _money("unit_price_gross", 4),
        sa.Column("price_manual", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "discount_percent", sa.Numeric(5, 2), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("tax_rate", sa.Numeric(5, 2), server_default=sa.text("19"), nullable=False),
        _money("total_gross", nullable=True),
        sa.CheckConstraint(
            "kind IN ('item', 'free', 'text', 'heading', 'subtotal')",
            name="ck_auftraege_lines_kind",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_auftraege_lines_discount",
        ),
    )
    op.create_index("ix_auftraege_lines_order_id", "auftraege_lines", ["order_id"])

    op.create_table(
        "auftraege_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        _created_at(),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "kind IN ('confirmation', 'delivery_note')", name="ck_auftraege_documents_kind"
        ),
        sa.UniqueConstraint("order_id", "kind", "revision", name="uq_auftraege_documents_revision"),
    )
    op.create_index("ix_auftraege_documents_order_id", "auftraege_documents", ["order_id"])

    op.create_table(
        "auftraege_texts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "name", name="uq_auftraege_texts_name"),
        sa.CheckConstraint("kind IN ('intro', 'closing', 'line')", name="ck_auftraege_texts_kind"),
    )

    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
