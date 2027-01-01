"""Eingangsrechnungen 0.97: wer die Umsatzsteuer schuldet, die nicht auf dem Beleg steht (Ausland,
§ 13b UStG, Einfuhr). Bleibt wie das Konto nach dem Buchen änderbar.

Revision ID: e014_steuerschuld
Revises: e013_sammelauftrag
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e014_steuerschuld"
down_revision: str | Sequence[str] | None = "e013_sammelauftrag"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_CHILD = """
CREATE OR REPLACE FUNCTION ei_guard_child() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'ei_lines'
       AND (to_jsonb(NEW) - ARRAY['account', 'account_source', 'tax_case', 'case_rate'])
           = (to_jsonb(OLD) - ARRAY['account', 'account_source', 'tax_case', 'case_rate']) THEN
        RETURN NEW;  -- Kontierung und Steuerschuld gehören zur Buchung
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

# Stand aus e004
GUARD_CHILD_OLD = """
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


def upgrade() -> None:
    op.add_column("ei_lines", sa.Column("tax_case", sa.String(20)))
    op.add_column("ei_lines", sa.Column("case_rate", sa.Numeric(5, 2)))
    op.create_check_constraint(
        "ck_ei_lines_tax_case",
        "ei_lines",
        "tax_case IN ('eu_service', 'eu_goods', 'third_service', 'domestic', 'import', 'none')",
    )
    op.create_check_constraint(
        "ck_ei_lines_tax_case_rate", "ei_lines", "tax_case IS NULL OR tax_rate = 0"
    )
    op.create_check_constraint(
        "ck_ei_lines_case_rate",
        "ei_lines",
        "(case_rate IS NOT NULL) = (tax_case IS NOT NULL AND tax_case IN "
        "('eu_service', 'eu_goods', 'third_service', 'domestic'))",
    )
    op.execute(GUARD_CHILD)


def downgrade() -> None:
    op.execute(GUARD_CHILD_OLD)
    for name in ("ck_ei_lines_case_rate", "ck_ei_lines_tax_case_rate", "ck_ei_lines_tax_case"):
        op.drop_constraint(name, "ei_lines", type_="check")
    op.drop_column("ei_lines", "case_rate")
    op.drop_column("ei_lines", "tax_case")
