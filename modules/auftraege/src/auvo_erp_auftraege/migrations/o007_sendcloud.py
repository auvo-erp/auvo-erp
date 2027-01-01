"""Aufträge: Labels über Sendcloud

Revision ID: o007_sendcloud
Revises: o006_versand
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "o007_sendcloud"
down_revision: str | Sequence[str] | None = "o006_versand"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SHIPMENT = (
    ("label_state", sa.String(20)),
    ("external_id", sa.String(100)),
    ("parcel_id", sa.BigInteger()),
    ("tracking_url", sa.String(1000)),
)


def upgrade() -> None:
    op.create_table(
        "auftraege_carrier_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column("public_key", sa.String(100), nullable=False),
        sa.Column("secret_encrypted", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", name="uq_auftraege_carrier_accounts_tenant"),
    )
    enable_rls("auftraege_carrier_accounts")
    op.add_column("auftraege_shipping_methods", sa.Column("option_code", sa.String(300)))
    op.add_column("auftraege_shipping_methods", sa.Column("contract_id", sa.BigInteger()))
    for name, kind in SHIPMENT:
        op.add_column("auftraege_shipments", sa.Column(name, kind))


def downgrade() -> None:
    for name, _ in reversed(SHIPMENT):
        op.drop_column("auftraege_shipments", name)
    op.drop_column("auftraege_shipping_methods", "contract_id")
    op.drop_column("auftraege_shipping_methods", "option_code")
    op.drop_table("auftraege_carrier_accounts")
