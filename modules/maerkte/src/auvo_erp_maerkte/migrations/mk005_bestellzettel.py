"""Märkte: Beschriftung des Bestellzettels als Einstellung

Neue Mandanten beginnen mit neutralen Feldern. Wer schon Märkte hat, behält die bisherigen.

Revision ID: mk005_bestellzettel
Revises: mk004_varianten
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "mk005_bestellzettel"
down_revision: str | Sequence[str] | None = "mk004_varianten"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = "0020_moduleinstellungen"


def upgrade() -> None:
    # je Mandant, RLS mit FORCE gilt auch für die Eigentümerin
    conn = op.get_bind()
    for tenant_id in conn.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(
            sa.text(
                """
                INSERT INTO module_settings (module_id, values)
                SELECT 'maerkte', jsonb_build_object(
                    'slip_item_label', 'Artikel, Größe, Farbe', 'slip_note_label', 'Text/Motiv'
                )
                WHERE EXISTS (SELECT 1 FROM maerkte_markets)
                ON CONFLICT DO NOTHING
                """
            )
        )
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def downgrade() -> None:
    pass  # die ältere Fassung kennt die Einstellung nicht und übergeht sie
