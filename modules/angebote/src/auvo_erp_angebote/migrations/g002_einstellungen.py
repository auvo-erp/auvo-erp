"""Angebote 0.6: Gültigkeit als Moduleinstellung (Einstellungen → Module → Angebote)

Der bisherige Wert aus `angebote_settings` wird in die Moduleinstellungen des Kerns
übernommen (nur wenn er vom Standard 30 abweicht und dort noch nichts steht), dann fällt die
Tabelle weg. Einmaliger Umzug in der Migration, sonst liest und schreibt das Modul
Moduleinstellungen nur über `core_api`.

Revision ID: g002_einstellungen
Revises: g001_angebote
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls

revision: str = "g002_einstellungen"
down_revision: str | Sequence[str] | None = "g001_angebote"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = "0020_moduleinstellungen"


def _per_tenant(sql: str) -> None:
    """Je Mandant ausführen (RLS mit FORCE gilt auch für die Eigentümerin)."""
    conn = op.get_bind()
    for tenant_id in conn.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(sa.text(sql))
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def upgrade() -> None:
    _per_tenant(
        """
        INSERT INTO module_settings (module_id, values)
        SELECT 'angebote', jsonb_build_object('validity_days', validity_days)
        FROM angebote_settings WHERE validity_days <> 30
        ON CONFLICT DO NOTHING
        """
    )
    op.drop_table("angebote_settings")


def downgrade() -> None:
    op.create_table(
        "angebote_settings",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            primary_key=True,
        ),
        sa.Column("validity_days", sa.Integer(), server_default=sa.text("30"), nullable=False),
    )
    enable_rls("angebote_settings")
    _per_tenant(
        """
        INSERT INTO angebote_settings (validity_days)
        SELECT (values->>'validity_days')::int FROM module_settings
        WHERE module_id = 'angebote' AND values ? 'validity_days'
        """
    )
