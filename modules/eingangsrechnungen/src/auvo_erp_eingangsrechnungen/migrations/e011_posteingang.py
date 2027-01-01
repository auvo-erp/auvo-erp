"""Eingangsrechnungen: Rechnungen aus dem persönlichen Posteingang

Revision ID: e011_posteingang
Revises: e010_ablauf
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e011_posteingang"
down_revision: str | Sequence[str] | None = "e010_ablauf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _sources(values: str) -> None:
    op.drop_constraint("ck_ei_imports_source", "ei_imports", type_="check")
    op.create_check_constraint("ck_ei_imports_source", "ei_imports", f"source IN ({values})")


def upgrade() -> None:
    op.add_column("ei_imports", sa.Column("inbox_message_id", sa.Uuid()))
    _sources("'upload', 'mail', 'inbox'")


def downgrade() -> None:
    conn = op.get_bind()
    for tenant_id in conn.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(sa.text("UPDATE ei_imports SET source = 'upload' WHERE source = 'inbox'"))
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))
    _sources("'upload', 'mail'")
    op.drop_column("ei_imports", "inbox_message_id")
