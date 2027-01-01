"""Datenschutz: Fristen je Mandant, Aufräumen alter Belege, Werbesperre (seit 0.71)

Revision ID: 0032_datenschutz_fristen
Revises: 0031_datenschutz
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032_datenschutz_fristen"
down_revision: str | Sequence[str] | None = "0031_datenschutz"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _kinds(*kinds: str) -> str:
    return f"kind IN ({', '.join(repr(k) for k in kinds)})"


def upgrade() -> None:
    op.add_column(
        "parties",
        sa.Column("no_marketing", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    for name, default in (("document_years", 8), ("letter_years", 6), ("contact_years", 3)):
        op.add_column(
            "privacy_settings",
            sa.Column(name, sa.Integer(), server_default=sa.text(str(default)), nullable=False),
        )
    op.add_column("privacy_settings", sa.Column("register_notes", sa.Text()))
    # gesetzliches Minimum: § 147 Abs. 3 AO, § 257 Abs. 4 HGB
    op.create_check_constraint(
        "ck_privacy_settings_years",
        "privacy_settings",
        "document_years BETWEEN 8 AND 30 AND letter_years BETWEEN 6 AND 30 "
        "AND contact_years BETWEEN 1 AND 30",
    )
    op.drop_constraint("ck_privacy_erasures_kind", "privacy_erasures", type_="check")
    op.create_check_constraint(
        "ck_privacy_erasures_kind",
        "privacy_erasures",
        _kinds("deleted", "locked", "contact", "documents"),
    )


def downgrade() -> None:
    op.drop_constraint("ck_privacy_erasures_kind", "privacy_erasures", type_="check")
    # NOT VALID: vorhandene Einträge „documents“ bleiben, die Löschliste ist unveränderbar
    op.execute(
        "ALTER TABLE privacy_erasures ADD CONSTRAINT ck_privacy_erasures_kind "
        f"CHECK ({_kinds('deleted', 'locked', 'contact')}) NOT VALID"
    )
    op.drop_constraint("ck_privacy_settings_years", "privacy_settings", type_="check")
    for name in ("register_notes", "contact_years", "letter_years", "document_years"):
        op.drop_column("privacy_settings", name)
    op.drop_column("parties", "no_marketing")
