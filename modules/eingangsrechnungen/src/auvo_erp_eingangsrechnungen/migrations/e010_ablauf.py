"""Eingangsrechnungen: Löschen erlaubt, wenn die gesetzliche Aufbewahrungsfrist vorbei ist (0.71)

Der Schutz (GoBD) galt bisher unbegrenzt. Gelöscht wird nur nach Freigabe im Datenschutz-Center;
die Datenbank prüft unabhängig davon, dass die Frist (§ 147 Abs. 3 und 4 AO) wirklich um ist.
Ändern bleibt verboten.

Revision ID: e010_ablauf
Revises: e009_kleinbelege
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e010_ablauf"
down_revision: str | Sequence[str] | None = "e009_kleinbelege"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _expired(day: str, years: int) -> str:
    """Die Frist beginnt mit dem Ende des Kalenderjahres."""
    return f"{day} < make_date(extract(year FROM current_date)::int - {years}, 1, 1)"


MUTABLE = (
    "ARRAY['status', 'paid_amount', 'notes', 'cancelled_at', 'cancel_reason', 'updated_at', "
    "'due_date']"
)


def _guard(expired: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION ei_guard_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.booked_at IS NOT NULL AND NOT ({expired}) THEN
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


def upgrade() -> None:
    op.execute(_guard(_expired("coalesce(OLD.invoice_date, OLD.booked_at::date)", 8)))


def downgrade() -> None:
    op.execute(_guard("false"))
