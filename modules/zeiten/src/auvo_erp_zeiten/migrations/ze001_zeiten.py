"""Zeiten: Tätigkeiten, erfasste Zeiten, geplante Stunden

Revision ID: ze001_zeiten
Revises:
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "ze001_zeiten"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("zeiten",)
depends_on: str | Sequence[str] | None = "0030_dateizweck_posteingang"


def _timestamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "zeiten_activities",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.UniqueConstraint("tenant_id", "name", name="uq_zeiten_activities_name"),
    )
    op.create_table(
        "zeiten_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("minutes", sa.Integer()),
        sa.Column(
            "activity_id",
            sa.Uuid(),
            sa.ForeignKey("zeiten_activities.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("note", sa.Text()),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")),
        sa.Column("order_id", sa.Uuid()),
        sa.Column("hourly_rate", sa.Numeric(10, 2)),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint(
            "minutes IS NULL OR minutes BETWEEN 1 AND 1440", name="ck_zeiten_entries_minutes"
        ),
        sa.CheckConstraint(
            "minutes IS NOT NULL OR started_at IS NOT NULL", name="ck_zeiten_entries_running"
        ),
    )
    op.create_index(
        "uq_zeiten_entries_running",
        "zeiten_entries",
        ["tenant_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("minutes IS NULL"),
    )
    op.create_index("ix_zeiten_entries_day", "zeiten_entries", ["tenant_id", "day"])
    op.create_index("ix_zeiten_entries_order", "zeiten_entries", ["tenant_id", "order_id"])
    op.create_index("ix_zeiten_entries_party_id", "zeiten_entries", ["party_id"])
    op.create_index("ix_zeiten_entries_activity_id", "zeiten_entries", ["activity_id"])
    op.create_table(
        "zeiten_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.UniqueConstraint("tenant_id", "order_id", name="uq_zeiten_plans_order"),
        sa.CheckConstraint("minutes > 0", name="ck_zeiten_plans_minutes"),
    )
    for table in ("zeiten_activities", "zeiten_entries", "zeiten_plans"):
        enable_rls(table)


def downgrade() -> None:
    for table in ("zeiten_plans", "zeiten_entries", "zeiten_activities"):
        op.drop_table(table)
