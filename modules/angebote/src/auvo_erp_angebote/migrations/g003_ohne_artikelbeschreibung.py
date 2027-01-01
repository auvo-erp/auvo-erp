"""Angebote: Artikelbeschreibung nicht mehr in Positionen

Positionen offener Belege, deren Text genau der Beschreibung des Artikels entspricht (früher
automatisch übernommen), werden geleert. Festgeschriebene Belege bleiben unverändert.

Revision ID: g003_ohne_artikelbeschreibung
Revises: g002_einstellungen
Create Date: 2026-12-16
"""

from collections.abc import Sequence

from alembic import op

revision: str = "g003_ohne_artikelbeschreibung"
down_revision: str | Sequence[str] | None = "g002_einstellungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('artikel_items') IS NOT NULL THEN
                UPDATE angebote_lines AS l
                   SET description = NULL
                  FROM angebote_quotes AS d, artikel_items AS i
                 WHERE d.id = l.quote_id
                   AND d.status IN ('draft', 'open')
                   AND i.id = l.item_id
                   AND l.description IS NOT NULL
                   AND l.description = i.description;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    pass  # geleerte Texte lassen sich nicht wiederherstellen (stehen am Artikel)
