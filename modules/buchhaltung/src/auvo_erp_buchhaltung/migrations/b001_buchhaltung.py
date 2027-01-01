"""Buchhaltung 0.1: Konten und EÜR in einem Modul (vorher Module `konten` und `eur`).

Die Tabellen der alten Module werden umbenannt (samt Constraints und Indizes, Daten bleiben):
`kt_accounts` → `bh_accounts`, `eur_manual_values` → `bh_eur_manual_values`,
`eur_closings` → `bh_eur_closings`. Ohne alte Module entstehen sie neu wie in deren Migrationen
k001 und e001.

Revision ID: b001_buchhaltung
Revises:
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import adopt_table, enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "b001_buchhaltung"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("buchhaltung",)
# adopt_table braucht Kern 0.36 (Modul ersetzt Modul)
depends_on: str | Sequence[str] | None = "0027_modul_ersetzt"


def _timestamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    if not adopt_table("kt_accounts", "bh_accounts"):
        op.create_table(
            "bh_accounts",
            sa.Column("id", sa.Uuid(), primary_key=True),
            tenant_column(),
            sa.Column("number", sa.String(8), nullable=False),
            sa.Column("own", sa.Boolean(), server_default=sa.text("false"), nullable=False),
            sa.Column("label", sa.String(200)),
            sa.Column("eur_code", sa.String(20)),
            sa.Column("hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
            _timestamp("created_at"),
            _timestamp("updated_at"),
            sa.UniqueConstraint("tenant_id", "number", name="uq_bh_accounts_number"),
            sa.CheckConstraint("number ~ '^[0-9]{4,8}$'", name="ck_bh_accounts_number"),
            sa.CheckConstraint(
                "NOT own OR (label IS NOT NULL AND eur_code IS NOT NULL)",
                name="ck_bh_accounts_own",
            ),
        )
        enable_rls("bh_accounts")

    if not adopt_table("eur_manual_values", "bh_eur_manual_values"):
        op.create_table(
            "bh_eur_manual_values",
            sa.Column("id", sa.Uuid(), primary_key=True),
            tenant_column(),
            sa.Column("year", sa.Integer(), nullable=False),
            sa.Column("code", sa.String(20), nullable=False),
            sa.Column("amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("note", sa.Text()),
            _timestamp("created_at"),
            _timestamp("updated_at"),
        )
        op.create_index("ix_bh_eur_manual_values_year", "bh_eur_manual_values", ["year"])
        enable_rls("bh_eur_manual_values")

    if not adopt_table("eur_closings", "bh_eur_closings"):
        op.create_table(
            "bh_eur_closings",
            sa.Column("id", sa.Uuid(), primary_key=True),
            tenant_column(),
            sa.Column("year", sa.Integer(), nullable=False),
            sa.Column("form_year", sa.Integer(), nullable=False),
            sa.Column("lines", postgresql.JSONB(), nullable=False),
            sa.Column("profit", sa.Numeric(14, 2), nullable=False),
            sa.Column("preliminary", sa.Boolean(), nullable=False),
            sa.Column("note", sa.Text()),
            sa.Column(
                "file_id",
                sa.Uuid(),
                sa.ForeignKey("files.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("closed_by", sa.Uuid()),
            _timestamp("closed_at"),
        )
        op.create_index("ix_bh_eur_closings_year", "bh_eur_closings", ["year"])
        enable_rls("bh_eur_closings")


def downgrade() -> None:
    op.drop_table("bh_eur_closings")
    op.drop_table("bh_eur_manual_values")
    op.drop_table("bh_accounts")
