"""Rechnungen: Rechnungen, Positionen, Abzüge, Zahlungen, Textbausteine; GoBD-Sperre

Revision ID: r001_rechnungen
Revises:
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "r001_rechnungen"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("rechnungen",)
# braucht Kundenstamm, Dateiablage und Belege aus dem Kern
depends_on: str | Sequence[str] | None = "0017_modulfelder_bilder"

TABLES = (
    "rechnungen_invoices",
    "rechnungen_lines",
    "rechnungen_deductions",
    "rechnungen_payments",
    "rechnungen_texts",
)

# Spalten, die sich nach dem Festschreiben noch ändern dürfen
MUTABLE = "ARRAY['status', 'paid_amount', 'sent_at', 'cancelled_at', 'notes', 'updated_at']"

GUARD_INVOICE = f"""
CREATE FUNCTION rechnungen_guard_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.finalized_at IS NOT NULL THEN
            RAISE EXCEPTION 'Festgeschriebene Rechnung % lässt sich nicht löschen (GoBD)',
                OLD.number;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.finalized_at IS NOT NULL
       AND (to_jsonb(NEW) - {MUTABLE}) IS DISTINCT FROM (to_jsonb(OLD) - {MUTABLE}) THEN
        RAISE EXCEPTION 'Festgeschriebene Rechnung % ist unveränderbar (GoBD)', OLD.number;
    END IF;
    RETURN NEW;
END $$;
"""

GUARD_CHILD = """
CREATE FUNCTION rechnungen_guard_child() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') AND EXISTS (
        SELECT 1 FROM rechnungen_invoices WHERE id = OLD.invoice_id AND finalized_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Positionen festgeschriebener Rechnungen sind unveränderbar (GoBD)';
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') AND EXISTS (
        SELECT 1 FROM rechnungen_invoices WHERE id = NEW.invoice_id AND finalized_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Positionen festgeschriebener Rechnungen sind unveränderbar (GoBD)';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
"""


def _money(name: str, scale: int = 2, nullable: bool = False) -> sa.Column:
    kwargs = {} if nullable else {"server_default": sa.text("0"), "nullable": False}
    return sa.Column(name, sa.Numeric(14, scale), **kwargs)


def _ts(name: str, default: bool = False) -> sa.Column:
    if default:
        return sa.Column(
            name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        )
    return sa.Column(name, sa.DateTime(timezone=True))


def _invoice_fk(name: str, ondelete: str, nullable: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.Uuid(),
        sa.ForeignKey("rechnungen_invoices.id", ondelete=ondelete),
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "rechnungen_invoices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("number", sa.String(40)),
        sa.Column("kind", sa.String(20), server_default=sa.text("'invoice'"), nullable=False),
        sa.Column("status", sa.String(20), server_default=sa.text("'draft'"), nullable=False),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="SET NULL")),
        sa.Column(
            "invoice_date", sa.Date(), server_default=sa.text("CURRENT_DATE"), nullable=False
        ),
        sa.Column("service_date", sa.Date(), nullable=False),
        sa.Column("service_date_end", sa.Date()),
        sa.Column("payment_terms_days", sa.Integer(), server_default=sa.text("14"), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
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
        _money("deducted_gross"),
        _money("amount_due"),
        _money("paid_amount"),
        sa.Column("small_business", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("custom", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("order_id", sa.Uuid()),
        sa.Column("order_number", sa.String(40)),
        _invoice_fk("cancels_id", "RESTRICT", nullable=True),
        sa.Column("pdf_file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT")),
        sa.Column("pdf_sha256", sa.String(64)),
        sa.Column("legacy", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("dolibarr_id", sa.Integer()),
        sa.Column("created_by", sa.Uuid()),
        _ts("finalized_at"),
        _ts("sent_at"),
        _ts("cancelled_at"),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.CheckConstraint(
            "kind IN ('invoice', 'advance', 'final', 'cancellation')",
            name="ck_rechnungen_invoices_kind",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'partial', 'paid', 'cancelled')",
            name="ck_rechnungen_invoices_status",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_rechnungen_invoices_discount",
        ),
        sa.CheckConstraint(
            "(finalized_at IS NULL) = (number IS NULL)", name="ck_rechnungen_invoices_number"
        ),
        sa.UniqueConstraint("tenant_id", "number", name="uq_rechnungen_invoices_number"),
        sa.UniqueConstraint("tenant_id", "dolibarr_id", name="uq_rechnungen_invoices_dolibarr_id"),
    )
    op.create_index(
        "ix_rechnungen_invoices_tenant_status", "rechnungen_invoices", ["tenant_id", "status"]
    )
    for column in ("party_id", "due_date", "order_id", "cancels_id"):
        op.create_index(f"ix_rechnungen_invoices_{column}", "rechnungen_invoices", [column])

    op.create_table(
        "rechnungen_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _invoice_fk("invoice_id", "CASCADE"),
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
            name="ck_rechnungen_lines_kind",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_rechnungen_lines_discount",
        ),
    )
    op.create_index("ix_rechnungen_lines_invoice_id", "rechnungen_lines", ["invoice_id"])

    op.create_table(
        "rechnungen_deductions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _invoice_fk("invoice_id", "CASCADE"),
        _invoice_fk("advance_id", "RESTRICT"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("advance_number", sa.String(40), nullable=False),
        sa.Column("advance_date", sa.Date(), nullable=False),
        _money("gross"),
        _money("net"),
        _money("vat"),
        sa.UniqueConstraint("invoice_id", "advance_id", name="uq_rechnungen_deductions_advance"),
    )
    op.create_index("ix_rechnungen_deductions_invoice_id", "rechnungen_deductions", ["invoice_id"])
    op.create_index("ix_rechnungen_deductions_advance_id", "rechnungen_deductions", ["advance_id"])

    op.create_table(
        "rechnungen_payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _invoice_fk("invoice_id", "RESTRICT"),
        sa.Column("paid_on", sa.Date(), nullable=False),
        _money("amount"),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("note", sa.String(200)),
        sa.Column("created_by", sa.Uuid()),
        _ts("created_at", default=True),
        sa.CheckConstraint(
            "method IN ('transfer', 'cash', 'card', 'paypal', 'other')",
            name="ck_rechnungen_payments_method",
        ),
        sa.CheckConstraint("amount <> 0", name="ck_rechnungen_payments_amount"),
    )
    op.create_index("ix_rechnungen_payments_invoice_id", "rechnungen_payments", ["invoice_id"])

    op.create_table(
        "rechnungen_texts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        _ts("archived_at"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_rechnungen_texts_name"),
        sa.CheckConstraint("kind IN ('intro', 'closing', 'line')", name="ck_rechnungen_texts_kind"),
    )

    for table in TABLES:
        enable_rls(table)

    # GoBD: festgeschriebene Rechnungen auch an der API vorbei unveränderbar
    op.execute(GUARD_INVOICE)
    op.execute(GUARD_CHILD)
    op.execute(
        "CREATE TRIGGER rechnungen_invoices_guard BEFORE UPDATE OR DELETE "
        "ON rechnungen_invoices FOR EACH ROW EXECUTE FUNCTION rechnungen_guard_invoice()"
    )
    for table in ("rechnungen_lines", "rechnungen_deductions"):
        op.execute(
            f"CREATE TRIGGER {table}_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION rechnungen_guard_child()"
        )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
    op.execute("DROP FUNCTION IF EXISTS rechnungen_guard_child()")
    op.execute("DROP FUNCTION IF EXISTS rechnungen_guard_invoice()")
