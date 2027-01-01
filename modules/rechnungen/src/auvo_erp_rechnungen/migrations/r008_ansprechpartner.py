"""Rechnungen: Ansprechpartner löschen, auch wenn er auf festgeschriebenen Belegen steht

Der Schutz festgeschriebener Rechnungen und ausgestellter Mahnungen wies auch das Leeren der
Zuordnung `contact_id` ab, das der Fremdschlüssel (SET NULL) beim Löschen auslöst. Der Beleg
selbst (PDF) ändert sich dadurch nicht. Einen anderen Ansprechpartner einzutragen bleibt verboten.

Revision ID: r008_ansprechpartner
Revises: r007_ohne_artikelbeschreibung
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "r008_ansprechpartner"
down_revision: str | Sequence[str] | None = "r007_ohne_artikelbeschreibung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
INVOICE_MUTABLE = (
    "ARRAY['status', 'paid_amount', 'sent_at', 'cancelled_at', 'notes', 'updated_at', "
    "'dunning_level', 'last_dunned_at', 'dunning_block']"
)
DUNNING_MUTABLE = "ARRAY['status', 'sent_at', 'cancelled_at', 'notes', 'updated_at']"
# `contact_id` nur ausnehmen, wenn er geleert wird
CLEARED = " - CASE WHEN NEW.contact_id IS NULL THEN 'contact_id' ELSE '' END"


def _guard_invoice(mutable: str) -> str:
    return f"""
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


def _guard_dunning(mutable: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION rechnungen_guard_dunning() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.issued_at IS NOT NULL THEN
            RAISE EXCEPTION 'Ausgestellte Mahnung % lässt sich nicht löschen', OLD.number;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.issued_at IS NOT NULL
       AND (to_jsonb(NEW) - {mutable}) IS DISTINCT FROM (to_jsonb(OLD) - {mutable}) THEN
        RAISE EXCEPTION 'Ausgestellte Mahnung % ist unveränderbar', OLD.number;
    END IF;
    RETURN NEW;
END $$;
"""


def upgrade() -> None:
    op.execute(_guard_invoice(INVOICE_MUTABLE + CLEARED))
    op.execute(_guard_dunning(DUNNING_MUTABLE + CLEARED))


def downgrade() -> None:
    op.execute(_guard_invoice(INVOICE_MUTABLE))
    op.execute(_guard_dunning(DUNNING_MUTABLE))
