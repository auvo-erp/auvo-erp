"""Bank 0.5: PayPal-Konten, rein geschäftliche Konten, E-Mail der Gegenseite, Regeln nach E-Mail

Revision ID: b003_paypal
Revises: b002_ausgaenge
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b003_paypal"
down_revision: str | Sequence[str] | None = "b002_ausgaenge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONTENT = [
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
]
IDENT = (
    "(kind = 'bank' AND iban IS NOT NULL AND email IS NULL) OR "
    "(kind = 'paypal' AND iban IS NULL AND email IS NOT NULL)"
)


def _private_check(columns: list[str]) -> None:
    op.drop_constraint("ck_bank_lines_private", "bank_lines", type_="check")
    op.create_check_constraint(
        "ck_bank_lines_private",
        "bank_lines",
        "status <> 'private' OR (" + " AND ".join(f"{c} IS NULL" for c in columns) + ")",
    )


def _rule_kinds(kinds: str) -> None:
    op.drop_constraint("ck_bank_rules_kind", "bank_rules", type_="check")
    op.create_check_constraint("ck_bank_rules_kind", "bank_rules", f"kind IN ({kinds})")


def upgrade() -> None:
    op.add_column(
        "bank_accounts",
        sa.Column("kind", sa.String(10), server_default=sa.text("'bank'"), nullable=False),
    )
    op.add_column("bank_accounts", sa.Column("email", sa.String(254)))
    op.add_column(
        "bank_accounts",
        sa.Column("business_only", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.alter_column("bank_accounts", "iban", existing_type=sa.String(34), nullable=True)
    op.create_unique_constraint("uq_bank_accounts_email", "bank_accounts", ["tenant_id", "email"])
    op.create_check_constraint(
        "ck_bank_accounts_kind", "bank_accounts", "kind IN ('bank', 'paypal')"
    )
    op.create_check_constraint("ck_bank_accounts_ident", "bank_accounts", IDENT)

    op.add_column("bank_lines", sa.Column("counterparty_email", sa.String(254)))
    _private_check(CONTENT[:6] + ["counterparty_email"] + CONTENT[6:])
    _rule_kinds("'iban', 'text', 'email'")


def downgrade() -> None:
    # PayPal kennt 0.4 nicht: Regeln nach E-Mail, Buchungen und Konten löschen
    op.execute("DELETE FROM bank_rules WHERE kind = 'email'")
    _rule_kinds("'iban', 'text'")
    _private_check(CONTENT)
    op.drop_column("bank_lines", "counterparty_email")
    op.execute(
        "UPDATE bank_lines SET status = 'open', result = NULL, done_at = NULL, done_by = NULL, "
        "transfer_line_id = NULL WHERE transfer_line_id IN (SELECT l.id FROM bank_lines l "
        "JOIN bank_accounts a ON a.id = l.account_id WHERE a.kind = 'paypal')"
    )
    op.execute(
        "DELETE FROM bank_lines WHERE account_id IN "
        "(SELECT id FROM bank_accounts WHERE kind = 'paypal')"
    )
    op.execute("DELETE FROM bank_accounts WHERE kind = 'paypal'")
    op.drop_constraint("ck_bank_accounts_ident", "bank_accounts", type_="check")
    op.drop_constraint("ck_bank_accounts_kind", "bank_accounts", type_="check")
    op.drop_constraint("uq_bank_accounts_email", "bank_accounts", type_="unique")
    op.alter_column("bank_accounts", "iban", existing_type=sa.String(34), nullable=False)
    op.drop_column("bank_accounts", "business_only")
    op.drop_column("bank_accounts", "email")
    op.drop_column("bank_accounts", "kind")
