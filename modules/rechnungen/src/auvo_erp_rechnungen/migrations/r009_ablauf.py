"""Rechnungen: Löschen erlaubt, wenn die gesetzliche Aufbewahrungsfrist vorbei ist (0.71)

Der Schutz (GoBD) galt bisher unbegrenzt. Gelöscht wird nur nach Freigabe im Datenschutz-Center;
die Datenbank prüft unabhängig davon, dass die Frist (§ 147 Abs. 3 und 4 AO) wirklich um ist.
Ändern bleibt verboten.

Revision ID: r009_ablauf
Revises: r008_ansprechpartner
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "r009_ablauf"
down_revision: str | Sequence[str] | None = "r008_ansprechpartner"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _expired(day: str, years: int) -> str:
    """Die Frist beginnt mit dem Ende des Kalenderjahres."""
    return f"{day} < make_date(extract(year FROM current_date)::int - {years}, 1, 1)"


CLEARED = " - CASE WHEN NEW.contact_id IS NULL THEN 'contact_id' ELSE '' END"
INVOICE = (
    "ARRAY['status', 'paid_amount', 'sent_at', 'cancelled_at', 'notes', 'updated_at', "
    "'dunning_level', 'last_dunned_at', 'dunning_block']" + CLEARED
)
DUNNING = "ARRAY['status', 'sent_at', 'cancelled_at', 'notes', 'updated_at']" + CLEARED


def _functions(invoice: str, dunning: str, file: str) -> tuple[str, ...]:
    return (
        f"""
CREATE OR REPLACE FUNCTION rechnungen_guard_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.finalized_at IS NOT NULL AND NOT ({invoice}) THEN
            RAISE EXCEPTION 'Festgeschriebene Rechnung % lässt sich nicht löschen (GoBD)',
                OLD.number;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.finalized_at IS NOT NULL
       AND (to_jsonb(NEW) - {INVOICE}) IS DISTINCT FROM (to_jsonb(OLD) - {INVOICE}) THEN
        RAISE EXCEPTION 'Festgeschriebene Rechnung % ist unveränderbar (GoBD)', OLD.number;
    END IF;
    RETURN NEW;
END $$;
""",
        f"""
CREATE OR REPLACE FUNCTION rechnungen_guard_dunning() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.issued_at IS NOT NULL AND NOT ({dunning}) THEN
            RAISE EXCEPTION 'Ausgestellte Mahnung % lässt sich nicht löschen', OLD.number;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.issued_at IS NOT NULL
       AND (to_jsonb(NEW) - {DUNNING}) IS DISTINCT FROM (to_jsonb(OLD) - {DUNNING}) THEN
        RAISE EXCEPTION 'Ausgestellte Mahnung % ist unveränderbar', OLD.number;
    END IF;
    RETURN NEW;
END $$;
""",
        f"""
CREATE OR REPLACE FUNCTION rechnungen_guard_invoice_file() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND EXISTS (
        SELECT 1 FROM rechnungen_invoices i WHERE i.id = OLD.invoice_id AND {file}
    ) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'Dateien zu Rechnungen sind unveränderbar (GoBD)';
END $$;
""",
    )


def upgrade() -> None:
    for sql in _functions(
        _expired("OLD.invoice_date", 8),
        _expired("OLD.dunning_date", 6),
        _expired("i.invoice_date", 8),
    ):
        op.execute(sql)


def downgrade() -> None:
    for sql in _functions("false", "false", "false"):
        op.execute(sql)
