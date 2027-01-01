"""Produktion: Stücklisten, Produktionsaufträge, Fertigmeldungen

Revision ID: pr001_produktion
Revises:
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "pr001_produktion"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("produktion",)
depends_on: str | Sequence[str] | None = "0030_dateizweck_posteingang"

TABLES = (
    "produktion_rezepte",
    "produktion_rezeptzeilen",
    "produktion_auftraege",
    "produktion_auftragszeilen",
    "produktion_fertigmeldungen",
    "produktion_fertigzeilen",
)


def _ts(name: str, default: bool = False) -> sa.Column:
    if default:
        return sa.Column(
            name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        )
    return sa.Column(name, sa.DateTime(timezone=True))


def _qty(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(14, 4), server_default=sa.text("'0'"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "produktion_rezepte",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("item_number", sa.String(40), nullable=False),
        sa.Column("item_name", sa.String(200), nullable=False),
        sa.Column("unit", sa.String(3), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("notes", sa.Text()),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.UniqueConstraint("tenant_id", "item_id", name="uq_produktion_rezepte_item"),
    )
    enable_rls("produktion_rezepte")
    op.create_index("ix_produktion_rezepte_item_id", "produktion_rezepte", ["item_id"])

    op.create_table(
        "produktion_rezeptzeilen",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "recipe_id",
            sa.Uuid(),
            sa.ForeignKey("produktion_rezepte.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("item_id", sa.Uuid()),
        sa.Column("item_number", sa.String(40)),
        sa.Column("item_name", sa.String(200)),
        sa.Column("unit", sa.String(3)),
        _qty("quantity_per_unit"),
        sa.Column("waste_percent", sa.Numeric(7, 3), server_default=sa.text("'0'"), nullable=False),
        sa.CheckConstraint("kind IN ('material', 'labor')", name="ck_produktion_rezept_kind"),
    )
    enable_rls("produktion_rezeptzeilen")

    op.create_table(
        "produktion_auftraege",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("number", sa.String(20), nullable=False),
        sa.Column(
            "recipe_id",
            sa.Uuid(),
            sa.ForeignKey("produktion_rezepte.id", ondelete="SET NULL"),
        ),
        sa.Column("product_item_id", sa.Uuid(), nullable=False),
        sa.Column("product_number", sa.String(40), nullable=False),
        sa.Column("product_name", sa.String(200), nullable=False),
        sa.Column("unit", sa.String(3), nullable=False),
        _qty("quantity"),
        _qty("completed_quantity"),
        sa.Column("status", sa.String(10), server_default=sa.text("'planned'"), nullable=False),
        sa.Column("start_date", sa.Date()),
        sa.Column("due_date", sa.Date()),
        sa.Column("external_order_id", sa.Uuid()),
        sa.Column("notes", sa.Text()),
        sa.Column("material_cost", sa.Numeric(14, 4)),
        sa.Column("labor_cost", sa.Numeric(14, 4)),
        sa.Column("overhead_cost", sa.Numeric(14, 4)),
        sa.Column("total_cost", sa.Numeric(14, 4)),
        sa.Column("cost_per_unit", sa.Numeric(14, 4)),
        sa.Column("sell_price_net", sa.Numeric(14, 4)),
        sa.Column("margin_per_unit", sa.Numeric(14, 4)),
        sa.Column("labor_hours", sa.Numeric(14, 4)),
        sa.Column("created_by", sa.Uuid()),
        _ts("started_at"),
        _ts("completed_at"),
        _ts("cancelled_at"),
        sa.Column("cancel_reason", sa.Text()),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.UniqueConstraint("tenant_id", "number", name="uq_produktion_auftraege_number"),
        sa.CheckConstraint(
            "status IN ('planned', 'running', 'done', 'cancelled')",
            name="ck_produktion_status",
        ),
    )
    enable_rls("produktion_auftraege")
    op.create_index(
        "ix_produktion_auftraege_status", "produktion_auftraege", ["tenant_id", "status"]
    )

    op.create_table(
        "produktion_auftragszeilen",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("produktion_auftraege.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "recipe_line_id",
            sa.Uuid(),
            sa.ForeignKey("produktion_rezeptzeilen.id", ondelete="SET NULL"),
        ),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("item_id", sa.Uuid()),
        sa.Column("item_number", sa.String(40)),
        sa.Column("item_name", sa.String(200)),
        sa.Column("unit", sa.String(3)),
        _qty("quantity_per_unit"),
        sa.Column("waste_percent", sa.Numeric(7, 3), server_default=sa.text("'0'"), nullable=False),
        _qty("required_quantity"),
        sa.Column("unit_price_net", sa.Numeric(14, 4)),
        sa.CheckConstraint("kind IN ('material', 'labor')", name="ck_produktion_zeile_kind"),
    )
    enable_rls("produktion_auftragszeilen")

    op.create_table(
        "produktion_fertigmeldungen",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("produktion_auftraege.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _qty("quantity"),
        sa.Column("completion_date", sa.Date(), nullable=False),
        sa.Column("notes", sa.Text()),
        _ts("cancelled_at"),
        sa.Column("cancel_reason", sa.Text()),
        sa.Column("created_by", sa.Uuid()),
        _ts("created_at", default=True),
        sa.CheckConstraint("quantity > 0", name="ck_produktion_fertig_menge"),
    )
    enable_rls("produktion_fertigmeldungen")

    op.create_table(
        "produktion_fertigzeilen",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "completion_id",
            sa.Uuid(),
            sa.ForeignKey("produktion_fertigmeldungen.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "order_line_id",
            sa.Uuid(),
            sa.ForeignKey("produktion_auftragszeilen.id", ondelete="SET NULL"),
        ),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("item_id", sa.Uuid()),
        sa.Column("item_number", sa.String(40)),
        sa.Column("item_name", sa.String(200)),
        sa.Column("unit", sa.String(3)),
        _qty("actual_quantity"),
    )
    enable_rls("produktion_fertigzeilen")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
