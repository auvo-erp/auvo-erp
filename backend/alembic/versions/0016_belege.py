"""Belege: Firmendaten je Mandant, Dokumentvorlagen, Dateizwecke template und logo

Revision ID: 0016_belege
Revises: 0015_dateizweck_beleg
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "0016_belege"
down_revision: str | Sequence[str] | None = "0015_dateizweck_beleg"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint(
        "ck_files_purpose",
        "files",
        "purpose IN ('mail_attachment', 'document', 'template', 'logo')",
    )

    op.create_table(
        "company_settings",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            primary_key=True,
        ),
        sa.Column("company_name", sa.String(200)),
        sa.Column("street", sa.String(200)),
        sa.Column("street2", sa.String(200)),
        sa.Column("postal_code", sa.String(20)),
        sa.Column("city", sa.String(100)),
        sa.Column("country", sa.String(2), server_default=sa.text("'DE'"), nullable=False),
        sa.Column("phone", sa.String(50)),
        sa.Column("fax", sa.String(50)),
        sa.Column("email", sa.String(254)),
        sa.Column("website", sa.String(200)),
        sa.Column("managers", sa.String(200)),
        sa.Column("tax_number", sa.String(30)),
        sa.Column("vat_id", sa.String(20)),
        sa.Column("register_court", sa.String(100)),
        sa.Column("register_number", sa.String(50)),
        sa.Column("bank_holder", sa.String(70)),
        sa.Column("bank_name", sa.String(100)),
        sa.Column("iban", sa.String(34)),
        sa.Column("bic", sa.String(11)),
        sa.Column("small_business", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("small_business_note", sa.String(500)),
        sa.Column("logo_file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="SET NULL")),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    enable_rls("company_settings")

    op.create_table(
        "document_templates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("kind", sa.String(80), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_document_templates_name"),
    )
    op.create_index(
        "uq_document_templates_default",
        "document_templates",
        ["tenant_id", "kind"],
        unique=True,
        postgresql_where=sa.text("is_default AND archived_at IS NULL"),
    )
    enable_rls("document_templates")


def downgrade() -> None:
    op.drop_table("document_templates")
    op.drop_table("company_settings")
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint(
        "ck_files_purpose", "files", "purpose IN ('mail_attachment', 'document')"
    )
