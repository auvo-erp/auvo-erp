"""Lager 0.6: Umbuchungen mit Grund und Storno

Bisherige Korrekturen bekommen den Grund „Korrektur“.

Revision ID: l004_umbuchungen
Revises: l003_eingangsrechnungen
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "l004_umbuchungen"
down_revision: str | Sequence[str] | None = "l003_eingangsrechnungen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REASONS = "('own_use', 'loss', 'sample', 'correction', 'other')"


def _per_tenant(sql: str) -> None:
    """Daten je Mandant ändern (RLS mit FORCE gilt auch für die Eigentümerin)."""
    conn = op.get_bind()
    for tenant_id in conn.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(sa.text(sql))
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def upgrade() -> None:
    op.add_column("lager_movements", sa.Column("reason_kind", sa.String(20)))
    op.add_column(
        "lager_movements",
        sa.Column(
            "reverses_id",
            sa.Uuid(),
            sa.ForeignKey("lager_movements.id", ondelete="RESTRICT"),
        ),
    )
    _per_tenant(
        "UPDATE lager_movements SET reason_kind = 'correction'"
        " WHERE kind = 'correction' AND reason_kind IS NULL"
    )
    op.create_check_constraint(
        "ck_lager_movements_reason_kind",
        "lager_movements",
        f"reason_kind IS NULL OR reason_kind IN {REASONS}",
    )
    op.create_check_constraint(
        "ck_lager_movements_correction_reason",
        "lager_movements",
        "kind <> 'correction' OR reason_kind IS NOT NULL",
    )
    op.create_unique_constraint("uq_lager_movements_reverses", "lager_movements", ["reverses_id"])


def downgrade() -> None:
    op.drop_constraint("uq_lager_movements_reverses", "lager_movements", type_="unique")
    op.drop_constraint("ck_lager_movements_correction_reason", "lager_movements", type_="check")
    op.drop_constraint("ck_lager_movements_reason_kind", "lager_movements", type_="check")
    op.drop_column("lager_movements", "reverses_id")
    op.drop_column("lager_movements", "reason_kind")
