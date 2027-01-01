"""Mandanten: tenants, tenant_id überall, Row-Level Security, Nummernkreise je Mandant

Bestehende Daten kommen in einen "Standard-Mandant" (Kurzname "standard"), der sich
per CLI umbenennen lässt: `uv run auvo-erp tenant rename standard "Firmenname"`.

RLS mit FORCE gilt auch für den Eigentümer der Tabellen (die App verbindet sich als
Eigentümer, eine eigene Datenbankrolle bräuchte Superuser-Rechte).

Revision ID: 0003_mandanten
Revises: 0002_eigene_felder
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_mandanten"
down_revision: str | Sequence[str] | None = "0002_eigene_felder"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Bestehende Tabellen, die einen Mandanten bekommen
EXISTING = ("parties", "contacts", "addresses", "field_definitions")
STANDARD = "(SELECT id FROM tenants WHERE slug = 'standard')"


def enable_rls(table: str) -> None:
    """Row-Level Security für eine mandantenbezogene Tabelle (auch für Module nutzbar)."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        "USING (tenant_id = auvo_current_tenant()) "
        "WITH CHECK (tenant_id = auvo_current_tenant())"
    )


def disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY tenant_isolation ON {table}")
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    # Mandant der laufenden Transaktion; leer/nicht gesetzt ergibt NULL
    op.execute(
        "CREATE FUNCTION auvo_current_tenant() RETURNS uuid LANGUAGE sql STABLE AS "
        "$$ SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid $$"
    )

    op.create_table(
        "tenants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(50), nullable=False, unique=True),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("slug ~ '^[a-z0-9][a-z0-9-]*$'", name="ck_tenants_slug"),
    )
    op.execute(
        "INSERT INTO tenants (id, name, slug) "
        "VALUES (gen_random_uuid(), 'Standard-Mandant', 'standard')"
    )

    for table in EXISTING:
        op.add_column(table, sa.Column("tenant_id", sa.Uuid(), nullable=True))
        op.execute(f"UPDATE {table} SET tenant_id = {STANDARD}")
        op.alter_column(
            table, "tenant_id", nullable=False, server_default=sa.text("auvo_current_tenant()")
        )
        op.create_foreign_key(f"{table}_tenant_id_fkey", table, "tenants", ["tenant_id"], ["id"])

    # Eindeutigkeit je Mandant
    op.drop_constraint("parties_number_key", "parties", type_="unique")
    op.create_unique_constraint("uq_parties_tenant_number", "parties", ["tenant_id", "number"])
    op.drop_index("ix_parties_display_name", "parties")
    op.create_index("ix_parties_tenant_display_name", "parties", ["tenant_id", "display_name"])
    op.drop_constraint("uq_field_definitions_entity_key", "field_definitions", type_="unique")
    op.create_unique_constraint(
        "uq_field_definitions_tenant_entity_key",
        "field_definitions",
        ["tenant_id", "entity", "key"],
    )

    # Nummernkreise je Mandant ersetzen die globale Sequenz
    op.create_table(
        "number_ranges",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            primary_key=True,
        ),
        sa.Column("key", sa.String(50), primary_key=True),
        sa.Column("next_value", sa.BigInteger(), nullable=False),
    )
    op.execute(
        "INSERT INTO number_ranges (tenant_id, key, next_value) "
        f"SELECT {STANDARD}, 'party', "
        "CASE WHEN is_called THEN last_value + 1 ELSE last_value END FROM party_number_seq"
    )
    op.execute(sa.schema.DropSequence(sa.Sequence("party_number_seq")))

    for table in (*EXISTING, "number_ranges"):
        enable_rls(table)


def downgrade() -> None:
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT count(*) FROM tenants")) != 1:
        raise RuntimeError("Zurückstufen nur mit genau einem Mandanten möglich")
    tenant = conn.scalar(sa.text("SELECT id FROM tenants"))
    conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})

    for table in (*EXISTING, "number_ranges"):
        disable_rls(table)

    op.execute(sa.schema.CreateSequence(sa.Sequence("party_number_seq", start=10001)))
    op.execute(
        "SELECT setval('party_number_seq', next_value, false) "
        "FROM number_ranges WHERE key = 'party'"
    )
    op.drop_table("number_ranges")

    op.drop_constraint(
        "uq_field_definitions_tenant_entity_key", "field_definitions", type_="unique"
    )
    op.create_unique_constraint(
        "uq_field_definitions_entity_key", "field_definitions", ["entity", "key"]
    )
    op.drop_index("ix_parties_tenant_display_name", "parties")
    op.create_index("ix_parties_display_name", "parties", ["display_name"])
    op.drop_constraint("uq_parties_tenant_number", "parties", type_="unique")
    op.create_unique_constraint("parties_number_key", "parties", ["number"])

    for table in EXISTING:
        op.drop_constraint(f"{table}_tenant_id_fkey", table, type_="foreignkey")
        op.drop_column(table, "tenant_id")

    op.drop_table("tenants")
    op.execute("DROP FUNCTION auvo_current_tenant()")
