"""Angebote: Angebote mit Positionen, Textbausteine, Einstellungen

Revision ID: g001_angebote
Revises:
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "g001_angebote"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("angebote",)
# braucht Kundenstamm, Dateiablage und Belege aus dem Kern
depends_on: str | Sequence[str] | None = "0017_modulfelder_bilder"

TABLES = ("angebote_quotes", "angebote_lines", "angebote_texts", "angebote_settings")


def _money(name: str, scale: int = 2, nullable: bool = False) -> sa.Column:
    kwargs = {} if nullable else {"server_default": sa.text("0"), "nullable": False}
    return sa.Column(name, sa.Numeric(14, scale), **kwargs)


def upgrade() -> None:
    op.create_table(
        "angebote_quotes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("number", sa.String(40)),
        sa.Column("status", sa.String(20), server_default=sa.text("'draft'"), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "replaces_id",
            sa.Uuid(),
            sa.ForeignKey("angebote_quotes.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "party_id",
            sa.Uuid(),
            sa.ForeignKey("parties.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="SET NULL")),
        sa.Column("quote_date", sa.Date(), server_default=sa.text("CURRENT_DATE"), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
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
        sa.Column("pdf_file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT")),
        sa.Column("dolibarr_id", sa.Integer()),
        sa.Column("created_by", sa.Uuid()),
        sa.Column("finalized_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'accepted', 'declined', 'replaced')",
            name="ck_angebote_quotes_status",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_angebote_quotes_discount",
        ),
        sa.UniqueConstraint("tenant_id", "number", name="uq_angebote_quotes_number"),
        sa.UniqueConstraint("tenant_id", "dolibarr_id", name="uq_angebote_quotes_dolibarr_id"),
    )
    op.create_index("ix_angebote_quotes_tenant_status", "angebote_quotes", ["tenant_id", "status"])
    op.create_index("ix_angebote_quotes_party_id", "angebote_quotes", ["party_id"])
    op.create_index("ix_angebote_quotes_replaces_id", "angebote_quotes", ["replaces_id"])

    op.create_table(
        "angebote_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "quote_id",
            sa.Uuid(),
            sa.ForeignKey("angebote_quotes.id", ondelete="CASCADE"),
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
            name="ck_angebote_lines_kind",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_angebote_lines_discount",
        ),
    )
    op.create_index("ix_angebote_lines_quote_id", "angebote_lines", ["quote_id"])

    op.create_table(
        "angebote_texts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "name", name="uq_angebote_texts_name"),
        sa.CheckConstraint("kind IN ('intro', 'closing', 'line')", name="ck_angebote_texts_kind"),
    )

    op.create_table(
        "angebote_settings",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            primary_key=True,
        ),
        sa.Column("validity_days", sa.Integer(), server_default=sa.text("30"), nullable=False),
    )

    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
