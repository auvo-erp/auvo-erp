#!/usr/bin/env bash
# Getrennte Datenbankrollen einrichten (Sicherheitsprüfung A4). Einmal im eigenen Terminal
# ausführen (fragt nach dem sudo-Passwort), wiederholbar. Gibt keine Passwörter aus.
#
#   auvo       Eigentümerin der Tabellen: Migrationen und Aufräumen (MIGRATION_DATABASE_URL)
#   auvo_app   Laufzeit der App und des Workers: nur Datenrechte, im Audit-Log nur lesen und
#              anfügen; RLS gilt für sie ohne Ausnahme (DATABASE_URL)
#   auvo_test  Eigentümerin der Testdatenbank, kommt nicht an die Entwicklungsdatenbank
#              (~/.auvo-test-db.env, für pytest und Claude Code)
#
# Alle drei bekommen neue Passwörter. Danach werden ~/.auvo-db.env und ~/.auvo-test-db.env
# neu geschrieben (Rechte 600), die Migrationen ausgeführt und die Dienste neu gestartet.
set -euo pipefail

DB_ENV="$HOME/.auvo-db.env"
TEST_ENV="$HOME/.auvo-test-db.env"
DEV_DB=auvo_erp
TEST_DB=auvo_erp_test
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# Nach deploy/production/install.sh gehört auvo_erp dem Betrieb: hier nichts mehr ändern
[[ ! -d /etc/auvo-erp ]] || { echo "Der Betrieb ist eingerichtet (docs/betrieb.md), Abbruch." >&2; exit 1; }
[[ -f "$DB_ENV" ]] || { echo "Fehlt: $DB_ENV" >&2; exit 1; }
umask 077

# Host und Port aus der bisherigen URL (Eigentümer-URL, falls schon getrennt)
read -r HOST PORT < <(python3 - "$DB_ENV" <<'PY'
import sys
from urllib.parse import urlsplit
values = dict(
    line.split("=", 1) for line in open(sys.argv[1]).read().splitlines() if "=" in line
)
url = urlsplit(values.get("MIGRATION_DATABASE_URL") or values["DATABASE_URL"])
print(url.hostname or "localhost", url.port or 5432)
PY
)

pw() { python3 -c 'import secrets; print(secrets.token_hex(24))'; }
OWNER_PW="$(pw)"; APP_PW="$(pw)"; TEST_PW="$(pw)"
url() { echo "postgresql+psycopg://$1:$2@$HOST:$PORT/$3"; }

# Neue Dateien erst vorbereiten, dann die Passwörter in der Datenbank setzen, dann tauschen
tmp_db="$(mktemp "$DB_ENV.XXXX")"; tmp_test="$(mktemp "$TEST_ENV.XXXX")"
trap 'rm -f "$tmp_db" "$tmp_test"' EXIT
{
  echo "# AuVo ERP – Zugang Entwicklungsdatenbank (deploy/setup-db-roles.sh). Nie ausgeben."
  echo "DATABASE_URL=$(url auvo_app "$APP_PW" "$DEV_DB")"
  echo "MIGRATION_DATABASE_URL=$(url auvo "$OWNER_PW" "$DEV_DB")"
} >"$tmp_db"
{
  echo "# AuVo ERP – nur Testdatenbank (wird bei jedem Testlauf geleert)"
  echo "AUVO_TEST_DATABASE_URL=$(url auvo_test "$TEST_PW" "$TEST_DB")"
} >"$tmp_test"

psql_su() { sudo -u postgres psql -X -q -v ON_ERROR_STOP=1 "$@"; }

echo "Rollen und Zugriffsrechte …"
psql_su -d postgres <<SQL
ALTER ROLE auvo WITH LOGIN PASSWORD '$OWNER_PW';
DO \$do\$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auvo_app') THEN
    CREATE ROLE auvo_app;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auvo_test') THEN
    CREATE ROLE auvo_test;
  END IF;
END
\$do\$;
ALTER ROLE auvo_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS
  PASSWORD '$APP_PW';
ALTER ROLE auvo_test WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS
  PASSWORD '$TEST_PW';
-- Tests dürfen die Rechte der App ausprobieren (SET ROLE), erben sie aber nicht
GRANT auvo_app TO auvo_test WITH INHERIT FALSE, SET TRUE;

REVOKE CONNECT, TEMPORARY ON DATABASE $DEV_DB FROM PUBLIC;
GRANT CONNECT ON DATABASE $DEV_DB TO auvo, auvo_app;
REVOKE CONNECT, TEMPORARY ON DATABASE $TEST_DB FROM PUBLIC;
REVOKE CONNECT ON DATABASE $TEST_DB FROM auvo;
ALTER DATABASE $TEST_DB OWNER TO auvo_test;
GRANT CONNECT ON DATABASE $TEST_DB TO auvo_test;
SQL

# Testdatenbank: Schema neu, gehört auvo_test (die Tests bauen es ohnehin jedes Mal neu auf)
psql_su -d "$TEST_DB" <<SQL
DROP SCHEMA IF EXISTS public CASCADE;
CREATE SCHEMA public AUTHORIZATION auvo_test;
SQL

# Entwicklungsdatenbank: Rechte für auvo_app (gleiche Regeln wie Migration 0011)
psql_su -d "$DEV_DB" <<SQL
GRANT USAGE ON SCHEMA public TO auvo_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO auvo_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO auvo_app;
REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM auvo_app;
REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM auvo_app;
ALTER DEFAULT PRIVILEGES FOR ROLE auvo GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO auvo_app;
ALTER DEFAULT PRIVILEGES FOR ROLE auvo GRANT USAGE, SELECT ON SEQUENCES TO auvo_app;
SQL

mv "$tmp_db" "$DB_ENV"; mv "$tmp_test" "$TEST_ENV"; chmod 600 "$DB_ENV" "$TEST_ENV"
trap - EXIT
echo "Zugangsdateien geschrieben: $DB_ENV, $TEST_ENV"

echo "Migrationen …"
(cd "$ROOT/backend" && uv run --no-sync alembic upgrade head)

echo "Prüfung …"
(cd "$ROOT/backend" && uv run --no-sync python - <<'PY'
from sqlalchemy import create_engine, text
from auvo_erp.config import get_settings

s = get_settings()
with create_engine(s.database_url).connect() as c:
    user = c.execute(text("SELECT current_user")).scalar_one()
    upd = c.execute(text("SELECT has_table_privilege('audit_log', 'UPDATE')")).scalar_one()
    sel = c.execute(text("SELECT has_table_privilege('parties', 'SELECT')")).scalar_one()
assert user == "auvo_app" and sel and not upd, (user, sel, upd)
print("App verbindet als auvo_app: Kunden lesbar, Audit-Log nicht änderbar – OK")
PY
)

if systemctl --user is-enabled auvo-erp-api >/dev/null 2>&1; then
  systemctl --user restart auvo-erp-api auvo-erp-worker
  echo "Dienste neu gestartet."
fi
echo "Fertig."
