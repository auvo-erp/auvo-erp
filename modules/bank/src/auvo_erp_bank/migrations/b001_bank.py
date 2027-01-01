"""Bank: Konten, eingelesene Buchungen, Zuordnungen zu Zahlungen, Regeln

Revision ID: b001_bank
Revises:
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "b001_bank"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("bank",)
# braucht den Kundenstamm des Kerns
depends_on: str | Sequence[str] | None = "0021_skonto"

TABLES = ("bank_accounts", "bank_lines", "bank_line_payments", "bank_rules")

CONTENT = (
    "booking_date",
    "value_date",
    "amount",
    "currency",
    "counterparty_name",
    "counterparty_iban",
    "remittance",
    "info",
    "end_to_end",
    "mandate_id",
)
PRIVATE_EMPTY = "status <> 'private' OR (" + " AND ".join(f"{c} IS NULL" for c in CONTENT) + ")"


def _ts(name: str, default: bool = False) -> sa.Column:
    if default:
        return sa.Column(
            name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        )
    return sa.Column(name, sa.DateTime(timezone=True))


def upgrade() -> None:
    op.create_table(
        "bank_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("iban", sa.String(34), nullable=False),
        sa.Column("bic", sa.String(11)),
        sa.Column("hash_salt", sa.String(64), nullable=False),
        sa.Column("balance", sa.Numeric(14, 2)),
        sa.Column("balance_date", sa.Date()),
        _ts("last_import_at"),
        _ts("archived_at"),
        _ts("created_at", default=True),
        sa.UniqueConstraint("tenant_id", "iban", name="uq_bank_accounts_iban"),
    )

    op.create_table(
        "bank_lines",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("bank_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("entry_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("booking_date", sa.Date()),
        sa.Column("value_date", sa.Date()),
        sa.Column("amount", sa.Numeric(14, 2)),
        sa.Column("currency", sa.String(3)),
        sa.Column("counterparty_name", sa.String(140)),
        sa.Column("counterparty_iban", sa.String(34)),
        sa.Column("remittance", sa.Text()),
        sa.Column("info", sa.String(500)),
        sa.Column("end_to_end", sa.String(64)),
        sa.Column("mandate_id", sa.String(64)),
        sa.Column("result", sa.String(10)),
        sa.Column("note", sa.String(200)),
        sa.Column("created_by", sa.Uuid()),
        _ts("created_at", default=True),
        sa.Column("done_by", sa.Uuid()),
        _ts("done_at"),
        sa.UniqueConstraint("tenant_id", "account_id", "entry_hash", name="uq_bank_lines_hash"),
        sa.CheckConstraint("status IN ('open', 'done', 'private')", name="ck_bank_lines_status"),
        sa.CheckConstraint(PRIVATE_EMPTY, name="ck_bank_lines_private"),
        sa.CheckConstraint(
            "status = 'private' OR (booking_date IS NOT NULL AND amount IS NOT NULL)",
            name="ck_bank_lines_content",
        ),
        sa.CheckConstraint(
            "(status = 'done') = (result IS NOT NULL) AND (result IS NULL OR result IN "
            "('invoice', 'matched', 'other'))",
            name="ck_bank_lines_result",
        ),
    )
    op.create_index("ix_bank_lines_account_id", "bank_lines", ["account_id"])

    op.create_table(
        "bank_line_payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "line_id", sa.Uuid(), sa.ForeignKey("bank_lines.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.UniqueConstraint("tenant_id", "payment_id", name="uq_bank_line_payments_payment"),
        sa.CheckConstraint("kind IN ('created', 'matched')", name="ck_bank_line_payments_kind"),
    )
    op.create_index("ix_bank_line_payments_line_id", "bank_line_payments", ["line_id"])

    op.create_table(
        "bank_rules",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("pattern", sa.String(140), nullable=False),
        sa.Column("classification", sa.String(10), nullable=False),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")),
        sa.Column("note", sa.String(200)),
        sa.Column("created_by", sa.Uuid()),
        _ts("created_at", default=True),
        sa.UniqueConstraint("tenant_id", "kind", "pattern", name="uq_bank_rules_pattern"),
        sa.CheckConstraint("kind IN ('iban', 'text')", name="ck_bank_rules_kind"),
        sa.CheckConstraint(
            "classification IN ('business', 'private')", name="ck_bank_rules_classification"
        ),
        sa.CheckConstraint(
            "party_id IS NULL OR classification = 'business'", name="ck_bank_rules_party"
        ),
    )
    op.create_index("ix_bank_rules_party_id", "bank_rules", ["party_id"])

    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
