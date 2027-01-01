"""Eingangsrechnungen 0.43: Fälligkeit bleibt nach dem Buchen änderbar (Zahlungsplanung, nicht
Inhalt des Belegs; jede Änderung steht im Audit-Log). Der Schutz lässt `due_date` zusätzlich zu.

Revision ID: e006_faelligkeit
Revises: e005_rechnungsimport
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e006_faelligkeit"
down_revision: str | Sequence[str] | None = "e005_rechnungsimport"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _guard(mutable: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION ei_guard_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.booked_at IS NOT NULL THEN
            RAISE EXCEPTION 'Gebuchte Eingangsrechnung % lässt sich nicht löschen (GoBD)',
                OLD.number;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.booked_at IS NOT NULL
       AND (to_jsonb(NEW) - {mutable}) IS DISTINCT FROM (to_jsonb(OLD) - {mutable}) THEN
        RAISE EXCEPTION 'Gebuchte Eingangsrechnung % ist unveränderbar (GoBD)', OLD.number;
    END IF;
    RETURN NEW;
END $$;
"""


OLD = "ARRAY['status', 'paid_amount', 'notes', 'cancelled_at', 'cancel_reason', 'updated_at']"
NEW = (
    "ARRAY['status', 'paid_amount', 'notes', 'cancelled_at', 'cancel_reason', 'updated_at', "
    "'due_date']"
)


def upgrade() -> None:
    op.execute(_guard(NEW))


def downgrade() -> None:
    op.execute(_guard(OLD))
