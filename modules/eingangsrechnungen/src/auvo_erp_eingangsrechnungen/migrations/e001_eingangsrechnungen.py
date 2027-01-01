"""Eingangsrechnungen: Belege, Positionen, Steuer je Satz, Dateien, Zahlungen

Revision ID: e001_eingangsrechnungen
Revises:
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "e001_eingangsrechnungen"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("eingangsrechnungen",)
# braucht Kundenstamm und Dateiablage des Kerns
depends_on: str | Sequence[str] | None = "0023_rechnungs_email"

TABLES = ("ei_invoices", "ei_lines", "ei_taxes", "ei_files", "ei_payments")

# Spalten, die sich nach dem Buchen noch ändern dürfen
MUTABLE = "ARRAY['status', 'paid_amount', 'notes', 'cancelled_at', 'cancel_reason', 'updated_at']"

GUARD_INVOICE = f"""
CREATE FUNCTION ei_guard_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.booked_at IS NOT NULL THEN
            RAISE EXCEPTION 'Gebuchte Eingangsrechnung % lässt sich nicht löschen (GoBD)',
                OLD.number;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.booked_at IS NOT NULL
       AND (to_jsonb(NEW) - {MUTABLE}) IS DISTINCT FROM (to_jsonb(OLD) - {MUTABLE}) THEN
        RAISE EXCEPTION 'Gebuchte Eingangsrechnung % ist unveränderbar (GoBD)', OLD.number;
    END IF;
    RETURN NEW;
END $$;
"""

GUARD_CHILD = """
CREATE FUNCTION ei_guard_child() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') AND EXISTS (
        SELECT 1 FROM ei_invoices WHERE id = OLD.invoice_id AND booked_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Positionen, Steuer und Dateien gebuchter Belege sind unveränderbar (GoBD)';
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') AND EXISTS (
        SELECT 1 FROM ei_invoices WHERE id = NEW.invoice_id AND booked_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Positionen, Steuer und Dateien gebuchter Belege sind unveränderbar (GoBD)';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
"""


def _money(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False)


def _ts(name: str, default: bool = False) -> sa.Column:
    if default:
        return sa.Column(
            name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        )
    return sa.Column(name, sa.DateTime(timezone=True))


def _invoice_fk(name: str = "invoice_id", ondelete: str = "CASCADE", **kw) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey("ei_invoices.id", ondelete=ondelete), **kw)


def upgrade() -> None:
    op.create_table(
        "ei_invoices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("number", sa.String(40)),
        sa.Column("kind", sa.String(20), server_default=sa.text("'invoice'"), nullable=False),
        sa.Column("status", sa.String(20), server_default=sa.text("'draft'"), nullable=False),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="RESTRICT")),
        sa.Column("supplier_name", sa.String(200)),
        sa.Column("supplier_number", sa.String(60)),
        sa.Column("invoice_date", sa.Date()),
        sa.Column("service_date", sa.Date()),
        sa.Column("service_date_end", sa.Date()),
        sa.Column("due_date", sa.Date()),
        sa.Column("skonto_percent", sa.Numeric(5, 2)),
        sa.Column("skonto_days", sa.Integer()),
        sa.Column("prices_gross", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _money("total_net"),
        _money("total_vat"),
        _money("total_gross"),
        _money("paid_amount"),
        sa.Column("iban", sa.String(34)),
        sa.Column("payment_reference", sa.String(140)),
        _invoice_fk("credit_for_id", ondelete="RESTRICT"),
        sa.Column("notes", sa.Text()),
        _ts("booked_at"),
        sa.Column("booked_by", sa.Uuid()),
        _ts("cancelled_at"),
        sa.Column("cancel_reason", sa.String(500)),
        sa.Column("created_by", sa.Uuid()),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.CheckConstraint("kind IN ('invoice', 'credit_note')", name="ck_ei_invoices_kind"),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'partial', 'paid', 'cancelled')",
            name="ck_ei_invoices_status",
        ),
        sa.CheckConstraint(
            "status = 'draft' OR party_id IS NOT NULL OR supplier_name IS NOT NULL",
            name="ck_ei_invoices_supplier",
        ),
        sa.CheckConstraint(
            "(status = 'draft') = (booked_at IS NULL)", name="ck_ei_invoices_booked"
        ),
        sa.CheckConstraint("(status = 'draft') = (number IS NULL)", name="ck_ei_invoices_number"),
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="ck_ei_invoices_cancelled"
        ),
        sa.CheckConstraint(
            "(skonto_percent IS NULL) = (skonto_days IS NULL)", name="ck_ei_invoices_skonto"
        ),
        sa.CheckConstraint(
            "total_net >= 0 AND total_vat >= 0 AND total_gross >= 0", name="ck_ei_invoices_totals"
        ),
        sa.UniqueConstraint("tenant_id", "number", name="uq_ei_invoices_number"),
    )
    op.create_index("ix_ei_invoices_party_id", "ei_invoices", ["party_id"])
    op.create_index("ix_ei_invoices_due_date", "ei_invoices", ["due_date"])
    op.create_index(
        "ix_ei_invoices_supplier_number", "ei_invoices", ["tenant_id", "supplier_number"]
    )

    op.create_table(
        "ei_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _invoice_fk(nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("supplier_item_number", sa.String(60)),
        sa.Column("quantity", sa.Numeric(14, 4), server_default=sa.text("1"), nullable=False),
        sa.Column("unit", sa.String(3)),
        sa.Column("unit_price", sa.Numeric(14, 4), nullable=False),
        sa.Column("tax_rate", sa.Numeric(5, 2), nullable=False),
        _money("amount"),
        sa.UniqueConstraint("invoice_id", "position", name="uq_ei_lines_position"),
    )
    op.create_index("ix_ei_lines_invoice_id", "ei_lines", ["invoice_id"])

    op.create_table(
        "ei_taxes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _invoice_fk(nullable=False),
        sa.Column("tax_rate", sa.Numeric(5, 2), nullable=False),
        _money("net"),
        _money("vat"),
        sa.UniqueConstraint("invoice_id", "tax_rate", name="uq_ei_taxes_rate"),
    )
    op.create_index("ix_ei_taxes_invoice_id", "ei_taxes", ["invoice_id"])

    op.create_table(
        "ei_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _invoice_fk(nullable=False),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        _ts("created_at", default=True),
        sa.CheckConstraint("role IN ('original', 'attachment')", name="ck_ei_files_role"),
    )
    op.create_index("ix_ei_files_invoice_id", "ei_files", ["invoice_id"])
    op.create_index("ix_ei_files_sha256", "ei_files", ["tenant_id", "sha256"])

    op.create_table(
        "ei_payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        _invoice_fk(ondelete="RESTRICT", nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        _money("amount"),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("note", sa.String(200)),
        _invoice_fk("related_invoice_id", ondelete="RESTRICT"),
        sa.Column("source", sa.String(40)),
        sa.Column("source_ref", sa.String(64)),
        sa.Column("created_by", sa.Uuid()),
        _ts("created_at", default=True),
        sa.CheckConstraint(
            "method IN ('transfer', 'cash', 'card', 'paypal', 'other', 'offset', 'skonto')",
            name="ck_ei_payments_method",
        ),
        sa.CheckConstraint("amount > 0", name="ck_ei_payments_amount"),
        sa.CheckConstraint("(source IS NULL) = (source_ref IS NULL)", name="ck_ei_payments_source"),
        sa.CheckConstraint(
            "(method = 'offset') = (related_invoice_id IS NOT NULL)",
            name="ck_ei_payments_offset",
        ),
    )
    op.create_index("ix_ei_payments_invoice_id", "ei_payments", ["invoice_id"])
    op.create_index("ix_ei_payments_source", "ei_payments", ["source", "source_ref"])

    for table in TABLES:
        enable_rls(table)

    # GoBD: gebuchte Belege auch an der API vorbei unveränderbar
    op.execute(GUARD_INVOICE)
    op.execute(GUARD_CHILD)
    op.execute(
        "CREATE TRIGGER ei_invoices_guard BEFORE UPDATE OR DELETE "
        "ON ei_invoices FOR EACH ROW EXECUTE FUNCTION ei_guard_invoice()"
    )
    for table in ("ei_lines", "ei_taxes", "ei_files"):
        op.execute(
            f"CREATE TRIGGER {table}_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION ei_guard_child()"
        )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
    op.execute("DROP FUNCTION IF EXISTS ei_guard_child()")
    op.execute("DROP FUNCTION IF EXISTS ei_guard_invoice()")
