"""Eingangsrechnungen 0.9: Rechnungsimport übernommen (vorher Modul `rechnungsimport`).

Die Tabelle `ri_imports` des alten Moduls wird zu `ei_imports` umbenannt (samt Constraints und
Indizes, Daten bleiben); ohne altes Modul entsteht sie neu wie in dessen Migration r001.

Revision ID: e005_rechnungsimport
Revises: e004_kontierung
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import adopt_table, enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "e005_rechnungsimport"
down_revision: str | Sequence[str] | None = "e004_kontierung"
branch_labels: str | Sequence[str] | None = None
# adopt_table braucht Kern 0.36 (Modul ersetzt Modul)
depends_on: str | Sequence[str] | None = "0027_modul_ersetzt"


def upgrade() -> None:
    if not adopt_table("ri_imports", "ei_imports"):
        op.create_table(
            "ei_imports",
            sa.Column("id", sa.Uuid(), primary_key=True),
            tenant_column(),
            sa.Column("source", sa.String(10), nullable=False),
            sa.Column("mail_from", sa.String(300)),
            sa.Column("mail_subject", sa.String(300)),
            sa.Column("message_id", sa.String(300)),
            sa.Column("received_at", sa.DateTime(timezone=True)),
            sa.Column("filename", sa.String(200), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("size", sa.Integer(), nullable=False),
            sa.Column("file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="SET NULL")),
            sa.Column(
                "attachments",
                postgresql.JSONB(astext_type=sa.Text()),
                server_default=sa.text("'[]'::jsonb"),
                nullable=False,
            ),
            sa.Column("format", sa.String(20)),
            sa.Column("status", sa.String(20), server_default=sa.text("'pending'"), nullable=False),
            sa.Column("duplicate_reason", sa.String(10)),
            sa.Column("message", sa.Text()),
            sa.Column("supplier_name", sa.String(200)),
            sa.Column("invoice_number", sa.String(60)),
            sa.Column("total_gross", sa.Numeric(14, 2)),
            sa.Column("invoice_id", sa.Uuid()),
            sa.Column("created_by", sa.Uuid()),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.CheckConstraint("source IN ('upload', 'mail')", name="ck_ei_imports_source"),
            sa.CheckConstraint(
                "status IN ('pending', 'imported', 'duplicate', 'unrecognized', 'error')",
                name="ck_ei_imports_status",
            ),
            sa.CheckConstraint(
                "duplicate_reason IS NULL OR duplicate_reason IN ('file', 'number')",
                name="ck_ei_imports_duplicate_reason",
            ),
            sa.CheckConstraint(
                "(status = 'duplicate') = (duplicate_reason IS NOT NULL)",
                name="ck_ei_imports_duplicate",
            ),
            sa.UniqueConstraint("tenant_id", "sha256", name="uq_ei_imports_sha256"),
        )
        op.create_index("ix_ei_imports_created", "ei_imports", ["tenant_id", "created_at"])
        op.create_index("ix_ei_imports_message", "ei_imports", ["tenant_id", "message_id"])
        enable_rls("ei_imports")


def downgrade() -> None:
    op.drop_table("ei_imports")
