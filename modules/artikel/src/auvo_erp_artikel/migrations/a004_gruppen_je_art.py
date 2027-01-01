"""Artikel 0.9: Warengruppen und Merkmale je Art (Produkt oder Leistung)

Bestehende Gruppen, an denen nur Leistungen hängen, werden Dienstleistungsgruppen; Merkmale,
deren Ausprägungen nur bei Leistungen verwendet werden, Dienstleistungsmerkmale. Alles andere
bleibt bei Produkten. Namen sind danach je Art eindeutig.

Revision ID: a004_gruppen_je_art
Revises: a003_einkaufskonto
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a004_gruppen_je_art"
down_revision: str | Sequence[str] | None = "a003_einkaufskonto"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KIND_CHECK = "kind IN ('product', 'service')"

# Ausprägungen eines Merkmals, die an Artikeln hängen (Aufpreise am Grundartikel, Varianten)
_USES = """
    SELECT i.kind FROM artikel_item_options o
      JOIN artikel_attribute_values v ON v.id = o.value_id
      JOIN artikel_items i ON i.id = o.item_id
     WHERE v.attribute_id = a.id
    UNION ALL
    SELECT i.kind FROM artikel_items i
      JOIN artikel_attribute_values v ON v.id = ANY (i.variant_value_ids)
     WHERE v.attribute_id = a.id
"""

# Gruppen und Merkmale, die nur bei Leistungen vorkommen, werden Leistungsgruppen bzw.
# -merkmale (im Test gegen Daten geprüft)
CATEGORIES_TO_SERVICE = (
    "UPDATE artikel_categories c SET kind = 'service'"
    " WHERE EXISTS (SELECT 1 FROM artikel_items i WHERE i.category_id = c.id)"
    " AND NOT EXISTS (SELECT 1 FROM artikel_items i"
    " WHERE i.category_id = c.id AND i.kind <> 'service')"
)
ATTRIBUTES_TO_SERVICE = (
    f"UPDATE artikel_attributes a SET kind = 'service'"
    f" WHERE EXISTS (SELECT 1 FROM ({_USES}) u)"
    f" AND NOT EXISTS (SELECT 1 FROM ({_USES}) u WHERE u.kind <> 'service')"
)


def _per_tenant(sql: str) -> None:
    """Daten je Mandant ändern (RLS mit FORCE gilt auch für die Eigentümerin)."""
    conn = op.get_bind()
    for tenant_id in conn.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(sa.text(sql))
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def upgrade() -> None:
    for table in ("artikel_categories", "artikel_attributes"):
        op.add_column(
            table,
            sa.Column("kind", sa.String(20), server_default=sa.text("'product'"), nullable=False),
        )
        op.create_check_constraint(f"ck_{table}_kind", table, KIND_CHECK)
        op.drop_constraint(f"uq_{table}_name", table, type_="unique")
        op.create_unique_constraint(f"uq_{table}_name", table, ["tenant_id", "kind", "name"])
    _per_tenant(CATEGORIES_TO_SERVICE)
    _per_tenant(ATTRIBUTES_TO_SERVICE)


def downgrade() -> None:
    for table in ("artikel_categories", "artikel_attributes"):
        op.drop_constraint(f"uq_{table}_name", table, type_="unique")
        op.create_unique_constraint(f"uq_{table}_name", table, ["tenant_id", "name"])
        op.drop_constraint(f"ck_{table}_kind", table, type_="check")
        op.drop_column(table, "kind")
