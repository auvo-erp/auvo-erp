"""Bank 0.44: Kontoart „Karte“ (guthabenbasierte Kreditkarte mit IBAN, z. B. C24 Mastercard)

Eine Karte hat wie ein Bankkonto eine IBAN; ihre Umsätze kommen als CSV (C24). Die Prüfung der
Kontoart und der Kennung lässt `card` zu.

Revision ID: b004_karte
Revises: b003_paypal
Create Date: 2026-12-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b004_karte"
down_revision: str | Sequence[str] | None = "b003_paypal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

IDENT_OLD = (
    "(kind = 'bank' AND iban IS NOT NULL AND email IS NULL) OR "
    "(kind = 'paypal' AND iban IS NULL AND email IS NOT NULL)"
)
IDENT_NEW = (
    "(kind IN ('bank', 'card') AND iban IS NOT NULL AND email IS NULL) OR "
    "(kind = 'paypal' AND iban IS NULL AND email IS NOT NULL)"
)


def _set(kinds: str, ident: str) -> None:
    op.drop_constraint("ck_bank_accounts_ident", "bank_accounts", type_="check")
    op.drop_constraint("ck_bank_accounts_kind", "bank_accounts", type_="check")
    op.create_check_constraint("ck_bank_accounts_kind", "bank_accounts", f"kind IN ({kinds})")
    op.create_check_constraint("ck_bank_accounts_ident", "bank_accounts", ident)


def upgrade() -> None:
    _set("'bank', 'paypal', 'card'", IDENT_NEW)


def downgrade() -> None:
    # 0.43 kennt keine Karten: sie werden wieder Bankkonten (IBAN bleibt)
    op.execute("UPDATE bank_accounts SET kind = 'bank' WHERE kind = 'card'")
    _set("'bank', 'paypal'", IDENT_OLD)
