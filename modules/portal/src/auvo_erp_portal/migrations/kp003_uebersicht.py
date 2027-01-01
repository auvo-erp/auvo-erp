"""Kundenportal: Freischaltung, Einmalcodes und Anmeldungen für die Übersicht

Revision ID: kp003_uebersicht
Revises: kp002_verbraucher
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "kp003_uebersicht"
down_revision: str | Sequence[str] | None = "kp002_verbraucher"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _at(name: str, **options) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def upgrade() -> None:
    op.create_table(
        "portal_access",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="CASCADE")),
        sa.Column("created_by", sa.Uuid()),
        _at("created_at", server_default=sa.func.now(), nullable=False),
        _at("invited_at"),
        _at("last_login_at"),
        sa.UniqueConstraint(
            "party_id",
            "contact_id",
            name="uq_portal_access_person",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_portal_access_contact_id", "portal_access", ["contact_id"])
    enable_rls("portal_access")
    op.create_table(
        "portal_codes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("request_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _at("expires_at", nullable=False),
    )
    enable_rls("portal_codes")
    op.create_table(
        "portal_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.String(254), nullable=False),
        _at("expires_at", nullable=False),
    )
    enable_rls("portal_sessions")


def downgrade() -> None:
    op.drop_table("portal_sessions")
    op.drop_table("portal_codes")
    op.drop_table("portal_access")
