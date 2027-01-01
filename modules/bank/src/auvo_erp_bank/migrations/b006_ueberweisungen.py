"""Bank 0.88: Überweisungen über FinTS (Aufträge mit Empfängerprüfung und Rückmeldung der Bank)

Revision ID: b006_ueberweisungen
Revises: b005_fints
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "b006_ueberweisungen"
down_revision: str | Sequence[str] | None = "b005_fints"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bank_transfers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("bank_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("transfer_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("recipient", sa.String(70), nullable=False),
        sa.Column("iban", sa.String(34), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("reference", sa.String(140), nullable=False),
        sa.Column("order_hash", sa.String(64)),
        sa.Column("payee_result", sa.String(10)),
        sa.Column("payee_name", sa.String(140)),
        sa.Column("message", sa.Text()),
        sa.Column("codes", sa.Text()),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by", sa.Uuid()),
        sa.CheckConstraint(
            "status IN ('check', 'sending', 'unclear', 'accepted', 'rejected')",
            name="ck_bank_transfers_status",
        ),
        sa.CheckConstraint("amount > 0", name="ck_bank_transfers_amount"),
    )
    op.create_index("ix_bank_transfers_account_id", "bank_transfers", ["account_id"])
    op.create_index("ix_bank_transfers_transfer_id", "bank_transfers", ["transfer_id"])
    op.create_index(
        "uq_bank_transfers_once",
        "bank_transfers",
        ["tenant_id", "transfer_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('sending', 'unclear', 'accepted')"),
    )
    enable_rls("bank_transfers")


def downgrade() -> None:
    op.drop_table("bank_transfers")
