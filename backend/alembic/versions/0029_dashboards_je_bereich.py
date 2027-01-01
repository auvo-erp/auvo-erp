"""Dashboards je Bereich der Navigation (Haupt-Dashboard „main“ und je Bereich eins)

Bestehende Dashboards und Vorlagen werden zum Haupt-Dashboard.

Revision ID: 0029_dashboards_je_bereich
Revises: 0028_rechnungsformat_standard
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_dashboards_je_bereich"
down_revision: str | Sequence[str] | None = "0028_rechnungsformat_standard"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# wie AREAS in dashboards/models.py; neue Bereiche brauchen eine neue Migration
AREAS = (
    "main",
    "stammdaten",
    "einkauf",
    "produktion",
    "warenwirtschaft",
    "verkauf",
    "finanzen",
    "weitere",
    "system",
)


def _per_tenant(sql: str) -> None:
    """Je Mandant ausführen (RLS mit FORCE gilt auch für die Eigentümerin)."""
    conn = op.get_bind()
    for tenant_id in conn.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(sa.text(sql))
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def upgrade() -> None:
    op.add_column(
        "dashboards",
        sa.Column("area", sa.String(20), nullable=False, server_default="main"),
    )
    op.create_check_constraint(
        "ck_dashboards_area", "dashboards", "area IN (" + ", ".join(f"'{a}'" for a in AREAS) + ")"
    )
    for owner in ("user", "role"):
        op.drop_constraint(f"uq_dashboards_{owner}", "dashboards", type_="unique")
        op.create_unique_constraint(
            f"uq_dashboards_{owner}", "dashboards", ["tenant_id", f"{owner}_id", "area"]
        )


def downgrade() -> None:
    _per_tenant("DELETE FROM dashboards WHERE area <> 'main'")
    for owner in ("user", "role"):
        op.drop_constraint(f"uq_dashboards_{owner}", "dashboards", type_="unique")
        op.create_unique_constraint(
            f"uq_dashboards_{owner}", "dashboards", ["tenant_id", f"{owner}_id"]
        )
    op.drop_constraint("ck_dashboards_area", "dashboards", type_="check")
    op.drop_column("dashboards", "area")
