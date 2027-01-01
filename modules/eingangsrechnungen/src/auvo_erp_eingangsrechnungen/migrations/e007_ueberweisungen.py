"""Eingangsrechnungen 0.56: vorbereitete Überweisungen (GiroCode), auch gesammelt je Lieferant.

Eigene Tabellen statt einer Spalte am Beleg: gebuchte Belege schützt der GoBD-Trigger.

Revision ID: e007_ueberweisungen
Revises: e006_faelligkeit
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "e007_ueberweisungen"
down_revision: str | Sequence[str] | None = "e006_faelligkeit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ei_transfers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="RESTRICT")),
        sa.Column("recipient", sa.String(70), nullable=False),
        sa.Column("iban", sa.String(34), nullable=False),
        sa.Column("bic", sa.String(11)),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("reference", sa.String(140), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("amount > 0", name="ck_ei_transfers_amount"),
    )
    op.create_index("ix_ei_transfers_party_id", "ei_transfers", ["party_id"])
    enable_rls("ei_transfers")
    op.create_table(
        "ei_transfer_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "transfer_id",
            sa.Uuid(),
            sa.ForeignKey("ei_transfers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invoice_id",
            sa.Uuid(),
            sa.ForeignKey("ei_invoices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("skonto", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.UniqueConstraint("transfer_id", "invoice_id", name="uq_ei_transfer_items_invoice"),
    )
    op.create_index("ix_ei_transfer_items_transfer_id", "ei_transfer_items", ["transfer_id"])
    op.create_index("ix_ei_transfer_items_invoice_id", "ei_transfer_items", ["invoice_id"])
    enable_rls("ei_transfer_items")


def downgrade() -> None:
    op.drop_table("ei_transfer_items")
    op.drop_table("ei_transfers")
