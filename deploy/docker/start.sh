#!/usr/bin/env bash
# Startet die Dienste aus compose.yaml: setup, migrate, api, worker, portal, web, maintenance;
# dazu demo aus compose.demo.yaml (Beispieldaten).
# Von Hand: backup und restore (docs/docker.md).
set -euo pipefail
source /opt/auvo-erp/lib.sh
umask 077

random() { python3 -c 'import secrets; print(secrets.token_hex(24))'; }

# Passwörter und Schlüssel beim ersten Start erzeugen (als root, ohne Netzwerk)
setup() {
  local app="$APP_KEYS/app.env" adm="$ADMIN_KEYS/verwaltung.env" db="$DB_KEYS/postgres" owner_pw app_pw
  if [[ ! -s "$app" || ! -s "$adm" || ! -s "$db" ]]; then
    # Neue Schlüssel zu einer vorhandenen Datenbank würden verschlüsselte Inhalte unlesbar machen
    [[ ! -e /datenbank/PG_VERSION ]] \
      || die "die Datenbank ist da, aber ihre Schlüssel fehlen (Volumes *-keys). Wiederherstellen: docs/docker.md"
    owner_pw="$(random)" app_pw="$(random)"
    random >"$db"
    printf 'MIGRATION_DATABASE_URL=postgresql+psycopg://auvo:%s@db:5432/%s\nOWNER_PW=%s\nAPP_PW=%s\n' \
      "$owner_pw" "$DB" "$owner_pw" "$app_pw" >"$adm"
    printf 'DATABASE_URL=postgresql+psycopg://auvo_app:%s@db:5432/%s\nAUVO_SECRET_KEY=%s\n' \
      "$app_pw" "$DB" "$(random)" >"$app"
    echo "Passwörter und Schlüssel erzeugt."
  fi
  chown -R 10001:10001 "$APP_KEYS" "$ADMIN_KEYS"
  chown 10001:10001 "$BACKUPS"
  chmod 700 "$APP_KEYS" "$ADMIN_KEYS" "$BACKUPS"
  # das Passwort liest auch der Container der Datenbank (Benutzer postgres, 999)
  chown -R 999:10001 "$DB_KEYS"
  chmod 750 "$DB_KEYS"
  chmod 440 "$db"
}

roles() {
  # Passwörter über die Standardeingabe, nie als Argument
  sql -d postgres <<SQL
SELECT 'CREATE ROLE auvo' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auvo') \gexec
SELECT 'CREATE ROLE auvo_app' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auvo_app') \gexec
ALTER ROLE auvo WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '$OWNER_PW';
ALTER ROLE auvo_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '$APP_PW';
SQL
}
grants() {
  sql -d postgres <<SQL
REVOKE CONNECT, TEMPORARY ON DATABASE $DB FROM PUBLIC;
GRANT CONNECT ON DATABASE $DB TO auvo, auvo_app;
SQL
}

migrate() {
  local new old m
  load_env
  new="$(version)"
  step "Datenbank vorbereiten"
  roles
  if [[ -z "$(sql -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname = '$DB'")" ]]; then
    sql -d postgres -c "CREATE DATABASE $DB OWNER auvo"
    set_db_version neu
  fi
  grants
  old="$(db_version)"
  if [[ "$old" == [0-9]* ]] && newer "$old" "$new"; then
    die "die Datenbank gehört zu Version $old, dieses Image ist älter ($new). Bitte AUVO_VERSION prüfen."
  fi
  if [[ "$old" != neu && "$old" != "$new" ]]; then
    step "Sichern vor dem Update von $old auf $new"
    backup
  fi
  step "Datenbank auf Version $new bringen"
  auvo-erp migrate || die "Migration fehlgeschlagen. Zurück zur alten Version: docs/docker.md"
  if [[ "$old" == neu ]]; then
    step "Module für den Anfang einschalten"
    for m in artikel angebote auftraege rechnungen eingangsrechnungen bank buchhaltung lager; do
      auvo-erp modules activate "$m" --tenant standard --yes
    done
  fi
  set_db_version "$new"
  step "Version $new ist bereit"
}

# Sichern und Wiederherstellen nie gleichzeitig: wartet, bis der andere Lauf fertig ist
lock() { exec 9>"$BACKUPS/.sperre"; flock 9; }
unlock() { exec 9>&-; }

# Sicherung mit Probe-Wiederherstellung wie deploy/production/backup.sh
backup() {
  local check="${DB}_pruefung" target tmp="$BACKUPS/.unfertig" filled missing tables
  [[ -d "$BACKUPS" && -w "$BACKUPS" ]] || die "$BACKUPS ist nicht beschreibbar"
  lock
  target="$BACKUPS/$(date +%Y-%m-%d_%H%M%S)"
  rm -rf "$tmp"
  mkdir "$tmp"
  filled="SELECT c.oid::regclass::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind = 'r' AND n.nspname = 'public'
    AND (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM (SELECT 1 FROM %s LIMIT 1) x',
         c.oid::regclass), false, true, '')))[1]::text::int > 0 ORDER BY 1"
  sql -d "$DB" -Atc "$filled" | sort >"$tmp/.vorher"
  admin pg_dump -Fc "$DB" >"$tmp/$DB.dump"
  grep '^AUVO_SECRET_KEY=' "$APP_KEYS/app.env" >"$tmp/schluessel.env"
  sql -d postgres -c "DROP DATABASE IF EXISTS $check"
  sql -d postgres -c "CREATE DATABASE $check TEMPLATE template0"
  sql -d postgres -c "REVOKE CONNECT, TEMPORARY ON DATABASE $check FROM PUBLIC"
  admin pg_restore --exit-on-error -d "$check" <"$tmp/$DB.dump"
  sql -d "$DB" -Atc "$filled" | sort >"$tmp/.nachher"
  sql -d "$check" -Atc "$filled" | sort >"$tmp/.probe"
  sql -d postgres -c "DROP DATABASE $check"
  [[ -s "$tmp/.probe" ]] || die "Probe-Wiederherstellung ist leer"
  # Die App läuft weiter: nur Tabellen vergleichen, die vorher und nachher Daten hatten
  missing="$(comm -12 "$tmp/.vorher" "$tmp/.nachher" | comm -23 - "$tmp/.probe")"
  [[ -z "$missing" ]] || die "in der Sicherung fehlen Daten: $missing"
  tables="$(wc -l <"$tmp/.probe")"
  rm -f "$tmp/.vorher" "$tmp/.nachher" "$tmp/.probe"
  mv "$tmp" "$target"
  find "$BACKUPS" -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime +14 -exec rm -rf {} +
  echo "Sicherung geprüft ($tables Tabellen mit Daten): ${target##*/}, $(du -sh "$target" | cut -f1)"
  unlock
}

restore() {
  local source="$BACKUPS/${1:-}" answer key
  [[ -n "${1:-}" && -s "$source/$DB.dump" && -s "$source/schluessel.env" ]] || {
    echo "Vorhandene Sicherungen:"
    find "$BACKUPS" -mindepth 1 -maxdepth 1 -type d -name '20*' -printf '  %f\n' | sort
    die "bitte eine davon angeben, z. B. restore 2027-01-31_023000"
  }
  load_env
  [[ "$(sql -d postgres -Atc "SELECT count(*) FROM pg_stat_activity WHERE usename = 'auvo_app'")" == 0 ]] \
    || die "AuVo ERP läuft noch, zuerst: docker compose stop web api worker portal maintenance"
  if [[ "${2:-}" != --ja ]]; then
    read -r -p "Alle jetzigen Daten durch die Sicherung $1 ersetzen? [ja/NEIN] " answer
    [[ "$answer" == ja ]] || die "abgebrochen"
  fi
  key="$(grep '^AUVO_SECRET_KEY=' "$source/schluessel.env")"
  lock
  step "Datenbank ersetzen"
  sql -d postgres -c "DROP DATABASE IF EXISTS $DB WITH (FORCE)"
  sql -d postgres -c "CREATE DATABASE $DB OWNER auvo TEMPLATE template0"
  admin pg_restore --exit-on-error -d "$DB" <"$source/$DB.dump"
  grants
  { grep -v '^AUVO_SECRET_KEY=' "$APP_KEYS/app.env"; echo "$key"; } >"$APP_KEYS/.neu"
  mv "$APP_KEYS/.neu" "$APP_KEYS/app.env"
  echo "Wiederhergestellt. Weiter mit: docker compose up -d"
}

# Jede Nacht ab 02:30 sichern und nach Fristen aufräumen; war der Rechner aus, beim nächsten Mal
maintenance() {
  local today stamp="$BACKUPS/.zuletzt"
  load_env
  trap 'exit 0' TERM INT
  while :; do
    today="$(date +%F)"
    if [[ "$(date +%H%M)" > 0229 && "$(cat "$stamp" 2>/dev/null)" != "$today" ]]; then
      # eigener Prozess: ein Fehler beendet den Dienst nicht, nach einer Stunde kommt der nächste Versuch
      if auvo-start backup && auvo-erp purge; then
        echo "$today" >"$stamp"
      else
        echo "Fehler: Sicherung oder Aufräumen fehlgeschlagen, neuer Versuch in einer Stunde" >&2
        sleep 3000 & wait $!
      fi
    fi
    sleep 600 & wait $!
  done
}

web() {
  python3 /opt/auvo-erp/nginx.py >/tmp/nginx.conf
  exec nginx -c /tmp/nginx.conf -g 'daemon off;'
}

# Beispieldaten anlegen. Der Prüfdienst für E-Rechnungen braucht beim Start etwas länger
demo() {
  for _ in {1..60}; do
    curl -s -o /dev/null --max-time 2 "${AUVO_ERECHNUNG_KOSIT_URL:-}" && break
    sleep 1
  done
  exec auvo-erp demo-data
}

serve() { # Modul, Port – nur aus den internen Netzen erreichbar, dort setzt web X-Forwarded-For
  load_env
  exec "$PYTHON" -m uvicorn "$1:create_app" --factory --host 0.0.0.0 --port "$2" \
    --proxy-headers --forwarded-allow-ips='*' --no-server-header --no-access-log
}

case "${1:-}" in
  setup | migrate | demo | backup | maintenance | web) "$1" ;;
  restore) shift; restore "$@" ;;
  api) serve auvo_erp.main 8000 ;;
  portal)
    [[ -n "${AUVO_PORTAL_URL:-}" ]] || die "für das Kundenportal fehlt AUVO_PORTAL_URL in der .env"
    serve auvo_erp.portal 8001
    ;;
  worker) exec auvo-erp worker ;;
  *) die "unbekannter Dienst „${1:-}“, gestartet wird mit compose.yaml (docs/docker.md)" ;;
esac
