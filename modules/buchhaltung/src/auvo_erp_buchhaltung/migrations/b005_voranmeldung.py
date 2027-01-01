"""Buchhaltung 0.94: Umsatzsteuer-Voranmeldung

Revision ID: b005_voranmeldung
Revises: b004_jahresabschluss
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column
from sqlalchemy.dialects import postgresql

revision: str = "b005_voranmeldung"
down_revision: str | Sequence[str] | None = "b004_jahresabschluss"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("bh_vat_years", "bh_vat_entries", "bh_vat_filings")


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "bh_vat_years",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(10), nullable=False),
        sa.Column("interval", sa.String(10), nullable=False),
        sa.Column("extension", sa.Boolean(), nullable=False),
        sa.Column("special_prepayment", sa.Numeric(14, 2)),
        sa.UniqueConstraint("tenant_id", "year", name="uq_bh_vat_years_year"),
        sa.CheckConstraint("method IN ('ist', 'soll')", name="ck_bh_vat_years_method"),
        sa.CheckConstraint(
            "interval IN ('month', 'quarter', 'none')", name="ck_bh_vat_years_interval"
        ),
    )
    op.create_table(
        "bh_vat_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("period", sa.Integer(), nullable=False),
        sa.Column("line", sa.Integer(), nullable=False),
        sa.Column("base", sa.Numeric(14, 2)),
        sa.Column("tax", sa.Numeric(14, 2)),
        sa.Column("note", sa.String(300), nullable=False),
        _created(),
    )
    op.create_table(
        "bh_vat_filings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("period", sa.Integer(), nullable=False),
        sa.Column("corrected", sa.Boolean(), nullable=False),
        sa.Column("values", postgresql.JSONB(), nullable=False),
        sa.Column("payment", sa.Numeric(14, 2), nullable=False),
        sa.Column("preliminary", sa.Boolean(), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("created_by", sa.Uuid()),
        _created(),
    )
    for name in ("entries", "filings"):
        op.create_index(
            f"ix_bh_vat_{name}_period", f"bh_vat_{name}", ["tenant_id", "year", "period"]
        )
    for table in TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
