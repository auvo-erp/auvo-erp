"""Kundenakte: Bankverbindungen der Kunden, Briefe und Briefvorlagen, Dateizweck letter

Revision ID: 0022_kundenakte
Revises: 0021_skonto
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "0022_kundenakte"
down_revision: str | Sequence[str] | None = "0021_skonto"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = "purpose IN ('mail_attachment', 'document', 'template', 'logo', 'image')"
_NEW = "purpose IN ('mail_attachment', 'document', 'template', 'logo', 'image', 'letter')"


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint("ck_files_purpose", "files", _NEW)

    op.create_table(
        "party_bank_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("iban", sa.String(34), nullable=False),
        sa.Column("bic", sa.String(11)),
        sa.Column("holder", sa.String(140)),
        sa.Column("note", sa.String(200)),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "party_id", "iban", name="uq_party_bank_accounts_iban"),
    )
    op.create_index("ix_party_bank_accounts_party_id", "party_bank_accounts", ["party_id"])
    op.create_index(
        "ix_party_bank_accounts_tenant_iban", "party_bank_accounts", ["tenant_id", "iban"]
    )
    enable_rls("party_bank_accounts")

    op.create_table(
        "letter_templates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "name", name="uq_letter_templates_name"),
    )
    enable_rls("letter_templates")

    op.create_table(
        "letters",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="SET NULL")),
        sa.Column("letter_date", sa.Date(), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_letters_party_id", "letters", ["party_id"])
    enable_rls("letters")


def downgrade() -> None:
    op.drop_table("letters")
    op.drop_table("letter_templates")
    op.drop_table("party_bank_accounts")
    op.execute("DELETE FROM files WHERE purpose = 'letter'")
    op.drop_constraint("ck_files_purpose", "files", type_="check")
    op.create_check_constraint("ck_files_purpose", "files", _OLD)
