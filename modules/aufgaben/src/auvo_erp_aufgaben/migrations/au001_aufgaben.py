"""Aufgaben: Aufgaben und Wiedervorlagen

Revision ID: au001_aufgaben
Revises:
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "au001_aufgaben"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("aufgaben",)
depends_on: str | Sequence[str] | None = "0030_dateizweck_posteingang"


def _timestamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _flag(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean(), server_default=sa.text("false"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "aufgaben_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("due", sa.Date()),
        sa.Column("due_time", sa.Time()),
        _flag("important"),
        sa.Column("repeat", sa.String(10)),
        sa.Column("planned", sa.Date()),
        sa.Column("repeat_day", sa.Integer()),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")),
        sa.Column("ref_type", sa.String(50)),
        sa.Column("ref_id", sa.Uuid()),
        sa.Column("ref_label", sa.String(200)),
        _flag("followup"),
        sa.Column("done_at", sa.DateTime(timezone=True)),
        sa.Column("done_reason", sa.String(100)),
        sa.Column("next_id", sa.Uuid(), sa.ForeignKey("aufgaben_tasks.id", ondelete="SET NULL")),
        sa.Column("created_by", sa.Uuid()),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint(
            "repeat IN ('daily', 'weekly', 'monthly', 'yearly')", name="ck_aufgaben_tasks_repeat"
        ),
        sa.CheckConstraint(
            "due IS NOT NULL OR (repeat IS NULL AND due_time IS NULL)",
            name="ck_aufgaben_tasks_due",
        ),
        sa.CheckConstraint("(ref_type IS NULL) = (ref_id IS NULL)", name="ck_aufgaben_tasks_ref"),
    )
    op.create_index(
        "ix_aufgaben_tasks_open",
        "aufgaben_tasks",
        ["tenant_id", "due"],
        postgresql_where=sa.text("done_at IS NULL"),
    )
    op.create_index("ix_aufgaben_tasks_ref", "aufgaben_tasks", ["tenant_id", "ref_type", "ref_id"])
    op.create_index("ix_aufgaben_tasks_party_id", "aufgaben_tasks", ["party_id"])
    enable_rls("aufgaben_tasks")


def downgrade() -> None:
    op.drop_table("aufgaben_tasks")
