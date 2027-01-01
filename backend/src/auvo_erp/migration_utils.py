"""Hilfen für Alembic-Migrationen des Kerns und der Module.

Jede Tabelle mit Mandantenbezug braucht die Spalte `tenant_id` und Row-Level Security mit
ENABLE + FORCE und der Policy `tenant_isolation`; `test_rls_waechter` prüft das für alle
Tabellen. Beim Zusammenlegen von Modulen übernimmt `adopt_table` die Tabellen des alten.
Beispiel in einer Modul-Migration:

    from auvo_erp.migration_utils import enable_rls, tenant_column

    op.create_table("hallo_notes", tenant_column(), sa.Column("id", sa.Uuid(), primary_key=True))
    enable_rls("hallo_notes")
"""

import sqlalchemy as sa
from alembic import op


def tenant_column() -> sa.Column:
    """Spalte `tenant_id` mit dem Mandanten der laufenden Transaktion als Standardwert."""
    return sa.Column(
        "tenant_id",
        sa.Uuid(),
        sa.ForeignKey("tenants.id"),
        server_default=sa.text("auvo_current_tenant()"),
        nullable=False,
    )


def enable_rls(table: str) -> None:
    """Row-Level Security einschalten; FORCE, weil die App als Tabelleneigentümer verbindet."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        "USING (tenant_id = auvo_current_tenant()) "
        "WITH CHECK (tenant_id = auvo_current_tenant())"
    )


def adopt_table(old: str, new: str) -> bool:
    """Tabelle eines ersetzten Moduls übernehmen (seit 0.36): umbenennen samt Constraints,
    Indizes, Sequenzen und Triggern, deren Name den alten Tabellennamen enthält. RLS-Policy,
    Rechte, Daten und Fremdschlüssel bleiben.

    Gibt False zurück, wenn es die alte Tabelle nicht gibt; dann legt die Migration die neue an:

        if not adopt_table("rechnungsimport_documents", "eingangsrechnungen_import_documents"):
            op.create_table("eingangsrechnungen_import_documents", ...)
            enable_rls("eingangsrechnungen_import_documents")
    """
    conn = op.get_bind()
    exists = conn.execute(sa.text("SELECT to_regclass(:n) IS NOT NULL"), {"n": old}).scalar_one()
    if not exists:
        return False
    if conn.execute(sa.text("SELECT to_regclass(:n) IS NOT NULL"), {"n": new}).scalar_one():
        raise RuntimeError(f"Tabelle {new} gibt es schon, {old} kann nicht übernommen werden")

    def renamed(name: str) -> str:
        result = name.replace(old, new)
        if len(result) > 63:
            raise RuntimeError(f"Name zu lang für PostgreSQL (63 Zeichen): {result}")
        return result

    op.execute(f'ALTER TABLE "{old}" RENAME TO "{new}"')
    oid = conn.execute(sa.text("SELECT to_regclass(:n)::oid"), {"n": new}).scalar_one()
    constraints = conn.execute(
        sa.text("SELECT conname FROM pg_constraint WHERE conrelid = :o"), {"o": oid}
    ).scalars()
    for name in list(constraints):
        if old in name:
            op.execute(f'ALTER TABLE "{new}" RENAME CONSTRAINT "{name}" TO "{renamed(name)}"')
    # Indizes, die nicht zu einem Constraint gehören (die sind oben schon umbenannt)
    indexes = conn.execute(
        sa.text(
            "SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
            "WHERE i.indrelid = :o"
        ),
        {"o": oid},
    ).scalars()
    for name in list(indexes):
        if old in name:
            op.execute(f'ALTER INDEX "{name}" RENAME TO "{renamed(name)}"')
    sequences = conn.execute(
        sa.text(
            "SELECT s.relname FROM pg_class s JOIN pg_depend d ON d.objid = s.oid "
            "WHERE s.relkind = 'S' AND d.refobjid = :o AND d.deptype IN ('a', 'i')"
        ),
        {"o": oid},
    ).scalars()
    for name in list(sequences):
        if old in name:
            op.execute(f'ALTER SEQUENCE "{name}" RENAME TO "{renamed(name)}"')
    triggers = conn.execute(
        sa.text("SELECT tgname FROM pg_trigger WHERE tgrelid = :o AND NOT tgisinternal"),
        {"o": oid},
    ).scalars()
    for name in list(triggers):
        if old in name:
            op.execute(f'ALTER TRIGGER "{name}" ON "{new}" RENAME TO "{renamed(name)}"')
    return True
