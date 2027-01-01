"""Kundenstamm: Parteien, Ansprechpartner, Adressen

Revision ID: 0001_kundenstamm
Revises:
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_kundenstamm"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("core",)
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.execute(sa.schema.CreateSequence(sa.Sequence("party_number_seq", start=10001)))

    op.create_table(
        "parties",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("number", sa.String(32), nullable=False, unique=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("company_name", sa.String(200)),
        sa.Column("legal_form", sa.String(50)),
        sa.Column("salutation", sa.String(50)),
        sa.Column("first_name", sa.String(100)),
        sa.Column("last_name", sa.String(100)),
        sa.Column("display_name", sa.String(250), nullable=False),
        sa.Column("is_customer", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("is_supplier", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_prospect", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("email", sa.String(254)),
        sa.Column("phone", sa.String(50)),
        sa.Column("website", sa.String(200)),
        sa.Column("vat_id", sa.String(20)),
        sa.Column("tax_number", sa.String(30)),
        sa.Column("leitweg_id", sa.String(50)),
        sa.Column("invoice_format", sa.String(20), server_default=sa.text("'pdf'"), nullable=False),
        sa.Column("payment_terms_days", sa.Integer(), server_default=sa.text("14"), nullable=False),
        sa.Column(
            "tags", postgresql.ARRAY(sa.String(50)), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("notes", sa.Text()),
        sa.Column("custom", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.CheckConstraint("kind IN ('company', 'sole_trader', 'person')", name="ck_parties_kind"),
        sa.CheckConstraint(
            "invoice_format IN ('pdf', 'zugferd', 'xrechnung')", name="ck_parties_invoice_format"
        ),
    )
    op.create_index("ix_parties_display_name", "parties", ["display_name"])

    op.create_table(
        "contacts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("salutation", sa.String(50)),
        sa.Column("first_name", sa.String(100)),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("position", sa.String(100)),
        sa.Column("department", sa.String(100)),
        sa.Column("email", sa.String(254)),
        sa.Column("phone", sa.String(50)),
        sa.Column("mobile", sa.String(50)),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("custom", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_contacts_party_id", "contacts", ["party_id"])

    op.create_table(
        "addresses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("street", sa.String(200), nullable=False),
        sa.Column("street2", sa.String(200)),
        sa.Column("postal_code", sa.String(20), nullable=False),
        sa.Column("city", sa.String(100), nullable=False),
        sa.Column("country", sa.String(2), server_default=sa.text("'DE'"), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("kind IN ('billing', 'shipping', 'postal')", name="ck_addresses_kind"),
    )
    op.create_index("ix_addresses_party_id", "addresses", ["party_id"])


def downgrade() -> None:
    op.drop_table("addresses")
    op.drop_table("contacts")
    op.drop_table("parties")
    op.execute(sa.schema.DropSequence(sa.Sequence("party_number_seq")))
