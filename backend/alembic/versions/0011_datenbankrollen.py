"""Rechte der Laufzeit-Rolle auvo_app (Sicherheitsprüfung A4)

Die App verbindet sich im Betrieb als `auvo_app`: nur Datenrechte, nicht Eigentümerin. So
gilt Row-Level Security auch ohne FORCE, und die App kann RLS, Trigger oder Tabellen nicht
ändern. Im Audit-Log darf sie nur lesen und anfügen; aufräumen (`auvo-erp purge`) und
migrieren läuft als Eigentümerin (`AUVO_MIGRATION_DATABASE_URL`).

Die Rolle legt `deploy/setup-db-roles.sh` an und vergibt dabei die Rechte auch selbst (für
Datenbanken, die schon auf diesem Stand sind). Gibt es die Rolle nicht, tut die Migration
nichts.

Revision ID: 0011_datenbankrollen
Revises: 0010_kundenmail
Create Date: 2026-12-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_datenbankrollen"
down_revision: str | Sequence[str] | None = "0010_kundenmail"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "auvo_app"

# Gleiche Rechte wie in deploy/setup-db-roles.sh. Im aktuellen Schema (im Betrieb `public`),
# damit Migrationen in einem anderen Schema (Tests) nichts an `public` ändern.
GRANTS = f"""
EXECUTE format('GRANT USAGE ON SCHEMA %I TO {APP_ROLE}', current_schema());
EXECUTE format(
  'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %I TO {APP_ROLE}',
  current_schema());
EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA %I TO {APP_ROLE}', current_schema());
REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM {APP_ROLE};
REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM {APP_ROLE};
ALTER DEFAULT PRIVILEGES GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE};
ALTER DEFAULT PRIVILEGES GRANT USAGE, SELECT ON SEQUENCES TO {APP_ROLE};
"""


def upgrade() -> None:
    op.execute(
        f"""
DO $do$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
    {GRANTS}
  END IF;
END
$do$;
"""
    )


def downgrade() -> None:
    op.execute(
        f"""
DO $do$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
    ALTER DEFAULT PRIVILEGES REVOKE ALL ON TABLES FROM {APP_ROLE};
    ALTER DEFAULT PRIVILEGES REVOKE ALL ON SEQUENCES FROM {APP_ROLE};
    EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM {APP_ROLE}', current_schema());
    EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA %I FROM {APP_ROLE}', current_schema());
    EXECUTE format('REVOKE USAGE ON SCHEMA %I FROM {APP_ROLE}', current_schema());
  END IF;
END
$do$;
"""
    )
