"""Eingangsrechnungen 0.5: Konto je Position, gelernte Konten je Lieferant; das Konto bleibt
nach dem Buchen änderbar (Trigger lässt an Positionen nur `account`/`account_source` zu).

Revision ID: e004_kontierung
Revises: e003_artikelzuordnung
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "e004_kontierung"
down_revision: str | Sequence[str] | None = "e003_artikelzuordnung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# wie e001, dazu die Ausnahme für das Konto an Positionen
GUARD_CHILD = """
CREATE OR REPLACE FUNCTION ei_guard_child() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'ei_lines'
       AND (to_jsonb(NEW) - ARRAY['account', 'account_source'])
           = (to_jsonb(OLD) - ARRAY['account', 'account_source']) THEN
        RETURN NEW;  -- Kontierung gehört zur Buchung, nicht zum Beleg
    END IF;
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

GUARD_CHILD_OLD = """
CREATE OR REPLACE FUNCTION ei_guard_child() RETURNS trigger LANGUAGE plpgsql AS $$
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


def upgrade() -> None:
    op.add_column("ei_lines", sa.Column("account", sa.String(8)))
    op.add_column("ei_lines", sa.Column("account_source", sa.String(10)))
    op.create_check_constraint(
        "ck_ei_lines_account_source",
        "ei_lines",
        "account_source IN ('manual', 'item', 'learned', 'supplier', 'default')",
    )
    op.execute(GUARD_CHILD)

    op.create_table(
        "ei_account_rules",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("key", sa.String(300), nullable=False),
        sa.Column("account", sa.String(8), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "party_id", "key", name="uq_ei_account_rules_key"),
    )
    op.create_index("ix_ei_account_rules_party_id", "ei_account_rules", ["party_id"])
    enable_rls("ei_account_rules")


def downgrade() -> None:
    op.drop_table("ei_account_rules")
    op.execute(GUARD_CHILD_OLD)
    op.drop_constraint("ck_ei_lines_account_source", "ei_lines")
    op.drop_column("ei_lines", "account_source")
    op.drop_column("ei_lines", "account")
