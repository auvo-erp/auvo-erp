"""Aufträge: Bezeichnung der Freigabe als Einstellung

Neue Mandanten beginnen mit „Freigabe“. Wer schon Aufträge hat, behält „Druckfreigabe“.

Revision ID: o008_bezeichnung
Revises: o007_sendcloud
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "o008_bezeichnung"
down_revision: str | Sequence[str] | None = "o007_sendcloud"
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
                SELECT 'auftraege', jsonb_build_object('approval_label', 'Druckfreigabe')
                WHERE EXISTS (SELECT 1 FROM auftraege_orders)
                ON CONFLICT DO NOTHING
                """
            )
        )
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def downgrade() -> None:
    pass  # die ältere Fassung kennt die Einstellung nicht und übergeht sie
