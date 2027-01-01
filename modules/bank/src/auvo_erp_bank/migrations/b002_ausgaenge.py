"""Bank 0.4: Ausgänge, Kontierung ohne Beleg, Umbuchungen, Zahlungen aus Eingangsrechnungen

Revision ID: b002_ausgaenge
Revises: b001_bank
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b002_ausgaenge"
down_revision: str | Sequence[str] | None = "b001_bank"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TAX_RATE = "tax_rate IS NULL OR (account IS NOT NULL AND tax_rate >= 0 AND tax_rate < 100)"


def _result_check(results: str) -> None:
    op.drop_constraint("ck_bank_lines_result", "bank_lines", type_="check")
    op.create_check_constraint(
        "ck_bank_lines_result",
        "bank_lines",
        f"(status = 'done') = (result IS NOT NULL) AND (result IS NULL OR result IN ({results}))",
    )


def upgrade() -> None:
    op.add_column("bank_lines", sa.Column("account", sa.String(8)))
    op.add_column("bank_lines", sa.Column("tax_rate", sa.Numeric(5, 2)))
    op.add_column(
        "bank_lines",
        sa.Column(
            "transfer_line_id", sa.Uuid(), sa.ForeignKey("bank_lines.id", ondelete="SET NULL")
        ),
    )
    op.create_index("ix_bank_lines_transfer_line_id", "bank_lines", ["transfer_line_id"])
    _result_check("'invoice', 'matched', 'other', 'transfer'")
    op.create_check_constraint(
        "ck_bank_lines_account", "bank_lines", "account IS NULL OR result = 'other'"
    )
    op.create_check_constraint("ck_bank_lines_tax_rate", "bank_lines", TAX_RATE)
    op.create_check_constraint(
        "ck_bank_lines_transfer", "bank_lines", "transfer_line_id IS NULL OR result = 'transfer'"
    )

    op.add_column(
        "bank_line_payments",
        sa.Column("module", sa.String(20), server_default=sa.text("'rechnungen'"), nullable=False),
    )
    op.create_check_constraint(
        "ck_bank_line_payments_module",
        "bank_line_payments",
        "module IN ('rechnungen', 'eingangsrechnungen')",
    )

    op.add_column("bank_rules", sa.Column("account", sa.String(8)))
    op.add_column("bank_rules", sa.Column("tax_rate", sa.Numeric(5, 2)))
    op.create_check_constraint(
        "ck_bank_rules_account", "bank_rules", "account IS NULL OR classification = 'business'"
    )
    op.create_check_constraint("ck_bank_rules_tax_rate", "bank_rules", TAX_RATE)


def downgrade() -> None:
    op.drop_constraint("ck_bank_rules_tax_rate", "bank_rules", type_="check")
    op.drop_constraint("ck_bank_rules_account", "bank_rules", type_="check")
    op.drop_column("bank_rules", "tax_rate")
    op.drop_column("bank_rules", "account")
    # Zahlungen aus Eingangsrechnungen kennt 0.3 nicht
    op.execute("DELETE FROM bank_line_payments WHERE module <> 'rechnungen'")
    op.drop_constraint("ck_bank_line_payments_module", "bank_line_payments", type_="check")
    op.drop_column("bank_line_payments", "module")
    # Ausgänge und Umbuchungen kennt 0.3 nicht: Ausgänge löschen, Umbuchungen wieder öffnen
    op.execute("DELETE FROM bank_lines WHERE amount < 0")
    op.execute(
        "UPDATE bank_lines SET status = 'open', result = NULL, done_at = NULL, done_by = NULL, "
        "transfer_line_id = NULL "
        "WHERE result = 'transfer'"
    )
    op.drop_constraint("ck_bank_lines_transfer", "bank_lines", type_="check")
    op.drop_constraint("ck_bank_lines_tax_rate", "bank_lines", type_="check")
    op.drop_constraint("ck_bank_lines_account", "bank_lines", type_="check")
    _result_check("'invoice', 'matched', 'other'")
    op.drop_index("ix_bank_lines_transfer_line_id", table_name="bank_lines")
    op.drop_column("bank_lines", "transfer_line_id")
    op.drop_column("bank_lines", "tax_rate")
    op.drop_column("bank_lines", "account")
