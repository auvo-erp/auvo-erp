# Gemeinsames der Container (wird eingebunden, nicht gestartet). shellcheck shell=bash
APP_KEYS=/schluessel/app             # Zugang der App und AUVO_SECRET_KEY
ADMIN_KEYS=/schluessel/verwaltung    # Zugang der Eigentümerin, nur Migration und Pflege
DB_KEYS=/schluessel/datenbank        # Passwort des Datenbankverwalters
BACKUPS=/sicherungen
DB=auvo_erp
[[ -z "${AUVO_DEMO:-}" ]] || DB=auvo_erp_demo  # Beispieldaten (compose.demo.yaml), nie neben echten
PYTHON=/opt/auvo-erp/.venv/bin/python

die() { echo "Fehler: $*" >&2; exit 1; }
step() { printf '== %s\n' "$*"; }
version() { "$PYTHON" -c 'import auvo_erp; print(auvo_erp.__version__)'; }

# Zugänge laden, soweit dieser Container sie sehen darf. Leere Angaben zählen als nicht gesetzt.
load_env() {
  local f
  for f in "$APP_KEYS/app.env" "$ADMIN_KEYS/verwaltung.env"; do
    if [[ -r "$f" ]]; then
      set -a
      # shellcheck source=/dev/null
      source "$f"
      set +a
    fi
  done
  [[ -n "${AUVO_PORTAL_URL:-}" ]] || unset AUVO_PORTAL_URL
}

# psql als Datenbankverwalter; Meldungen wie „existiert nicht, wird übersprungen“ unterdrücken
admin() {
  PGPASSWORD="$(<"$DB_KEYS/postgres")" PGOPTIONS="-c client_min_messages=warning" PGHOST=db PGUSER=postgres "$@"
}
sql() { admin psql -X -q -v ON_ERROR_STOP=1 "$@"; }

# Welche Version hat die Datenbank zuletzt migriert? „neu“ = noch leer, „unbekannt“ = ohne Angabe
db_version() {
  local there
  there="$(sql -d "$DB" -Atc "SELECT to_regclass('auvo_docker.stand') IS NOT NULL")"
  if [[ "$there" == t ]]; then sql -d "$DB" -Atc 'SELECT version FROM auvo_docker.stand'; else echo unbekannt; fi
}
set_db_version() {
  sql -d "$DB" <<SQL
CREATE SCHEMA IF NOT EXISTS auvo_docker;
CREATE TABLE IF NOT EXISTS auvo_docker.stand (version text NOT NULL);
DELETE FROM auvo_docker.stand;
INSERT INTO auvo_docker.stand VALUES ('$1');
SQL
}
# Ist Version $1 neuer als $2?
newer() { [[ "$1" != "$2" && "$(printf '%s\n' "$1" "$2" | sort -V | tail -n 1)" == "$1" ]]; }
