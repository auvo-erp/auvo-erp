"""Aufträge: Dateien (Druckdaten, Freigaben, Fotos) und Ordner auf dem Netzlaufwerk

Revision ID: o003_dateien
Revises: o002_ohne_artikelbeschreibung
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "o003_dateien"
down_revision: str | Sequence[str] | None = "o002_ohne_artikelbeschreibung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("auftraege_orders", sa.Column("folder", sa.String(500)))
    op.create_table(
        "auftraege_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("auftraege_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(127), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("note", sa.String(500)),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('print', 'approval', 'photo', 'other')", name="ck_auftraege_files_kind"
        ),
        sa.UniqueConstraint("order_id", "sha256", name="uq_auftraege_files_content"),
    )
    op.create_index("ix_auftraege_files_order_id", "auftraege_files", ["order_id"])
    enable_rls("auftraege_files")


def downgrade() -> None:
    op.drop_table("auftraege_files")
    op.drop_column("auftraege_orders", "folder")
