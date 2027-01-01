"""Mahnwesen: Mahnstufen, Basiszinssatz, Mahnungen mit Positionen; Mahnstand an der Rechnung

Revision ID: r002_mahnwesen
Revises: r001_rechnungen
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "r002_mahnwesen"
down_revision: str | Sequence[str] | None = "r001_rechnungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "rechnungen_dunning_levels",
    "rechnungen_base_rates",
    "rechnungen_dunnings",
    "rechnungen_dunning_items",
)

# Spalten festgeschriebener Rechnungen, die sich noch ändern dürfen (jetzt mit Mahnstand)
MUTABLE = (
    "ARRAY['status', 'paid_amount', 'sent_at', 'cancelled_at', 'notes', 'updated_at', "
    "'dunning_level', 'last_dunned_at', 'dunning_block']"
)
MUTABLE_OLD = "ARRAY['status', 'paid_amount', 'sent_at', 'cancelled_at', 'notes', 'updated_at']"

GUARD_INVOICE = """
CREATE OR REPLACE FUNCTION rechnungen_guard_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.finalized_at IS NOT NULL THEN
            RAISE EXCEPTION 'Festgeschriebene Rechnung % lässt sich nicht löschen (GoBD)',
                OLD.number;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.finalized_at IS NOT NULL
       AND (to_jsonb(NEW) - {mutable}) IS DISTINCT FROM (to_jsonb(OLD) - {mutable}) THEN
        RAISE EXCEPTION 'Festgeschriebene Rechnung % ist unveränderbar (GoBD)', OLD.number;
    END IF;
    RETURN NEW;
END $$;
"""

# Ausgestellte Mahnungen: nur Status, Versand, Storno, Notizen; nie löschen
DUNNING_MUTABLE = "ARRAY['status', 'sent_at', 'cancelled_at', 'notes', 'updated_at']"
GUARD_DUNNING = f"""
CREATE FUNCTION rechnungen_guard_dunning() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.issued_at IS NOT NULL THEN
            RAISE EXCEPTION 'Ausgestellte Mahnung % lässt sich nicht löschen', OLD.number;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.issued_at IS NOT NULL
       AND (to_jsonb(NEW) - {DUNNING_MUTABLE}) IS DISTINCT FROM
           (to_jsonb(OLD) - {DUNNING_MUTABLE}) THEN
        RAISE EXCEPTION 'Ausgestellte Mahnung % ist unveränderbar', OLD.number;
    END IF;
    RETURN NEW;
END $$;
"""

GUARD_DUNNING_ITEM = """
CREATE FUNCTION rechnungen_guard_dunning_item() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') AND EXISTS (
        SELECT 1 FROM rechnungen_dunnings WHERE id = OLD.dunning_id AND issued_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Positionen ausgestellter Mahnungen sind unveränderbar';
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') AND EXISTS (
        SELECT 1 FROM rechnungen_dunnings WHERE id = NEW.dunning_id AND issued_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Positionen ausgestellter Mahnungen sind unveränderbar';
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


def upgrade() -> None:
    # Spalten zuerst in der Sperre erlauben, dann anlegen (ALTER ändert keine Zeilen)
    op.execute(GUARD_INVOICE.format(mutable=MUTABLE))
    op.add_column(
        "rechnungen_invoices",
        sa.Column("dunning_level", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("rechnungen_invoices", sa.Column("last_dunned_at", sa.Date()))
    op.add_column("rechnungen_invoices", sa.Column("dunning_block", sa.String(200)))

    op.create_table(
        "rechnungen_dunning_levels",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("deadline_days", sa.Integer(), nullable=False),
        _money("fee"),
        sa.Column("interest", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("flat_fee", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("intro", sa.Text()),
        sa.Column("closing", sa.Text()),
        sa.UniqueConstraint("tenant_id", "level", name="uq_rechnungen_dunning_levels_level"),
        sa.CheckConstraint("level >= 1 AND level <= 9", name="ck_rechnungen_dunning_levels_level"),
        sa.CheckConstraint(
            "days >= 0 AND deadline_days >= 0", name="ck_rechnungen_dunning_levels_days"
        ),
        sa.CheckConstraint("fee >= 0", name="ck_rechnungen_dunning_levels_fee"),
    )

    op.create_table(
        "rechnungen_base_rates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("rate", sa.Numeric(5, 2), nullable=False),
        sa.UniqueConstraint("tenant_id", "valid_from", name="uq_rechnungen_base_rates_valid_from"),
    )

    op.create_table(
        "rechnungen_dunnings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("number", sa.String(40)),
        sa.Column("status", sa.String(20), server_default=sa.text("'draft'"), nullable=False),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="SET NULL")),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("level_name", sa.String(100), nullable=False),
        sa.Column("dunning_date", sa.Date(), nullable=False),
        sa.Column("deadline", sa.Date(), nullable=False),
        sa.Column("intro", sa.Text()),
        sa.Column("closing", sa.Text()),
        _money("open_total"),
        _money("interest_total"),
        _money("flat_fee_total"),
        _money("fee"),
        _money("total"),
        sa.Column("consumer", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("pdf_file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT")),
        sa.Column("pdf_sha256", sa.String(64)),
        sa.Column("created_by", sa.Uuid()),
        _ts("issued_at"),
        _ts("sent_at"),
        _ts("cancelled_at"),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.CheckConstraint(
            "status IN ('draft', 'issued', 'cancelled')", name="ck_rechnungen_dunnings_status"
        ),
        sa.CheckConstraint(
            "(issued_at IS NULL) = (number IS NULL)", name="ck_rechnungen_dunnings_number"
        ),
        sa.UniqueConstraint("tenant_id", "number", name="uq_rechnungen_dunnings_number"),
    )
    op.create_index(
        "ix_rechnungen_dunnings_tenant_status", "rechnungen_dunnings", ["tenant_id", "status"]
    )
    op.create_index("ix_rechnungen_dunnings_party_id", "rechnungen_dunnings", ["party_id"])

    op.create_table(
        "rechnungen_dunning_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "dunning_id",
            sa.Uuid(),
            sa.ForeignKey("rechnungen_dunnings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invoice_id",
            sa.Uuid(),
            sa.ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("invoice_number", sa.String(40), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        _money("amount_due"),
        _money("paid_amount"),
        _money("open_amount"),
        sa.Column("interest_from", sa.Date()),
        sa.Column("interest_days", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _money("interest"),
        _money("flat_fee"),
        sa.UniqueConstraint("dunning_id", "invoice_id", name="uq_rechnungen_dunning_items_invoice"),
    )
    op.create_index(
        "ix_rechnungen_dunning_items_dunning_id", "rechnungen_dunning_items", ["dunning_id"]
    )
    op.create_index(
        "ix_rechnungen_dunning_items_invoice_id", "rechnungen_dunning_items", ["invoice_id"]
    )

    for table in TABLES:
        enable_rls(table)

    op.execute(GUARD_DUNNING)
    op.execute(GUARD_DUNNING_ITEM)
    op.execute(
        "CREATE TRIGGER rechnungen_dunnings_guard BEFORE UPDATE OR DELETE "
        "ON rechnungen_dunnings FOR EACH ROW EXECUTE FUNCTION rechnungen_guard_dunning()"
    )
    op.execute(
        "CREATE TRIGGER rechnungen_dunning_items_guard BEFORE INSERT OR UPDATE OR DELETE "
        "ON rechnungen_dunning_items FOR EACH ROW "
        "EXECUTE FUNCTION rechnungen_guard_dunning_item()"
    )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
    op.execute("DROP FUNCTION IF EXISTS rechnungen_guard_dunning_item()")
    op.execute("DROP FUNCTION IF EXISTS rechnungen_guard_dunning()")
    # Spalten entfernen, dann die alte Sperre wiederherstellen
    op.drop_column("rechnungen_invoices", "dunning_block")
    op.drop_column("rechnungen_invoices", "last_dunned_at")
    op.drop_column("rechnungen_invoices", "dunning_level")
    op.execute(GUARD_INVOICE.format(mutable=MUTABLE_OLD))
