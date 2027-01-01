"""E-Rechnung: Format und Leitweg-ID je Rechnung, Dateien zur Rechnung aus anderen Modulen

Revision ID: r006_erechnung
Revises: r005_zahlungsherkunft
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "r006_erechnung"
down_revision: str | Sequence[str] | None = "r005_zahlungsherkunft"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = "0023_rechnungs_email"

# Dateien zur Rechnung sind nur anfügbar (GoBD); Aufräumen später als Eigentümerin
GUARD_FILE = """
CREATE FUNCTION rechnungen_guard_invoice_file() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Dateien zu Rechnungen sind unveränderbar (GoBD)';
END $$;
"""


def upgrade() -> None:
    # nicht in der Liste der änderbaren Spalten des GoBD-Triggers: nach dem Festschreiben fest
    op.add_column("rechnungen_invoices", sa.Column("einvoice_format", sa.String(20)))
    op.add_column("rechnungen_invoices", sa.Column("leitweg_id", sa.String(50)))
    op.create_check_constraint(
        "ck_rechnungen_invoices_einvoice_format",
        "rechnungen_invoices",
        "einvoice_format IN ('pdf', 'zugferd', 'xrechnung')",
    )
    op.create_table(
        "rechnungen_invoice_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "invoice_id",
            sa.Uuid(),
            sa.ForeignKey("rechnungen_invoices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("send", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "role IN ('einvoice', 'report')", name="ck_rechnungen_invoice_files_role"
        ),
    )
    op.create_index(
        "ix_rechnungen_invoice_files_invoice_id", "rechnungen_invoice_files", ["invoice_id"]
    )
    enable_rls("rechnungen_invoice_files")
    op.execute(GUARD_FILE)
    op.execute(
        "CREATE TRIGGER rechnungen_invoice_files_guard BEFORE UPDATE OR DELETE "
        "ON rechnungen_invoice_files FOR EACH ROW "
        "EXECUTE FUNCTION rechnungen_guard_invoice_file()"
    )


def downgrade() -> None:
    op.drop_table("rechnungen_invoice_files")
    op.execute("DROP FUNCTION IF EXISTS rechnungen_guard_invoice_file()")
    op.drop_constraint(
        "ck_rechnungen_invoices_einvoice_format", "rechnungen_invoices", type_="check"
    )
    op.drop_column("rechnungen_invoices", "leitweg_id")
    op.drop_column("rechnungen_invoices", "einvoice_format")
