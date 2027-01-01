"""Eigene Felder: Felddefinitionen

Revision ID: 0002_eigene_felder
Revises: 0001_kundenstamm
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_eigene_felder"
down_revision: str | Sequence[str] | None = "0001_kundenstamm"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "field_definitions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("entity", sa.String(50), nullable=False),
        sa.Column("key", sa.String(50), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("help_text", sa.Text()),
        sa.Column("field_type", sa.String(20), nullable=False),
        sa.Column("required", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("default_value", postgresql.JSONB()),
        sa.Column("config", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("group_name", sa.String(100)),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("searchable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_personal", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("sensitivity", sa.String(20), server_default=sa.text("'normal'"), nullable=False),
        sa.Column(
            "special_category", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("purpose", sa.Text()),
        sa.Column("legal_basis", sa.String(30)),
        sa.Column("retention_rule", sa.Text()),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("entity", "key", name="uq_field_definitions_entity_key"),
        sa.CheckConstraint("key ~ '^[a-z][a-z0-9_]*$'", name="ck_field_definitions_key"),
        sa.CheckConstraint(
            "field_type IN ('text', 'textarea', 'integer', 'decimal', 'currency', 'percent',"
            " 'date', 'datetime', 'boolean', 'select', 'multiselect', 'email', 'phone', 'url')",
            name="ck_field_definitions_field_type",
        ),
        sa.CheckConstraint(
            "sensitivity IN ('normal', 'sensitive')", name="ck_field_definitions_sensitivity"
        ),
        sa.CheckConstraint(
            "legal_basis IS NULL OR legal_basis IN ('consent', 'contract', 'legal_obligation',"
            " 'vital_interests', 'public_task', 'legitimate_interests')",
            name="ck_field_definitions_legal_basis",
        ),
        sa.CheckConstraint(
            "NOT is_personal OR (purpose IS NOT NULL AND legal_basis IS NOT NULL"
            " AND retention_rule IS NOT NULL)",
            name="ck_field_definitions_privacy",
        ),
    )


def downgrade() -> None:
    op.drop_table("field_definitions")
