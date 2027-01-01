"""Rechnungsformat „standard“ am Kunden (wie in den Einstellungen des Rechnungsmoduls)

Bisher stand „pdf“ als Standardwert; ein ausdrücklich gewähltes „nur PDF“ war davon nicht zu
unterscheiden. Entschieden 12.12.2026: alle bisherigen „pdf“ werden „standard“.

Revision ID: 0028_rechnungsformat_standard
Revises: 0027_modul_ersetzt
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_rechnungsformat_standard"
down_revision: str | Sequence[str] | None = "0027_modul_ersetzt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW = "('standard', 'pdf', 'zugferd', 'xrechnung')"
OLD = "('pdf', 'zugferd', 'xrechnung')"


def _per_tenant(sql: str) -> None:
    """UPDATE je Mandant (RLS mit FORCE gilt auch für die Eigentümerin)."""
    conn = op.get_bind()
    for tenant_id in conn.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(sa.text(sql))
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def upgrade() -> None:
    op.drop_constraint("ck_parties_invoice_format", "parties", type_="check")
    op.create_check_constraint("ck_parties_invoice_format", "parties", f"invoice_format IN {NEW}")
    op.alter_column("parties", "invoice_format", server_default=sa.text("'standard'"))
    _per_tenant("UPDATE parties SET invoice_format = 'standard' WHERE invoice_format = 'pdf'")


def downgrade() -> None:
    _per_tenant("UPDATE parties SET invoice_format = 'pdf' WHERE invoice_format = 'standard'")
    op.alter_column("parties", "invoice_format", server_default=sa.text("'pdf'"))
    op.drop_constraint("ck_parties_invoice_format", "parties", type_="check")
    op.create_check_constraint("ck_parties_invoice_format", "parties", f"invoice_format IN {OLD}")
