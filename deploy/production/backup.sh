#!/usr/bin/env bash
# Sicherung: Datenbank (mit allen Dateien und Belegen) und /etc/auvo-erp (mit AUVO_SECRET_KEY, ohne
# den sind verschlüsselte Inhalte verloren). Danach Probe-Wiederherstellung in eine eigene Datenbank.
# Läuft täglich als auvo-erp-backup.timer; von Hand: sudo /opt/auvo-erp/current/deploy/production/backup.sh
#
# Ziel /var/backups/auvo-erp (nur root) liegt auf demselben Rechner: zusätzlich extern sichern.
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/lib.sh"
need_root
KEEP_DAYS=14
CHECK_DB="${DB}_pruefung"
# ohne den Hinweis „existiert nicht, wird übersprungen“, der Normalfall ist
drop_check() {
  psql_su -d postgres -c "SET client_min_messages = warning" -c "DROP DATABASE IF EXISTS $CHECK_DB"
}
umask 077
cd /

install -d -m 700 "$BACKUPS"
target="$BACKUPS/$(date +%Y-%m-%d_%H%M%S)"
tmp="$BACKUPS/.unfertig"
rm -rf "$tmp"
mkdir "$tmp"
trap 'rm -rf "$tmp"; drop_check 2>/dev/null || true' EXIT

runuser -u postgres -- pg_dump -Fc "$DB" >"$tmp/$DB.dump"
runuser -u postgres -- pg_dumpall --roles-only --no-role-passwords >"$tmp/rollen.sql"
tar -czf "$tmp/etc.tar.gz" -C /etc auvo-erp

# Probe: wiederherstellen und Zeilen vergleichen. Zwischenzeitliche Änderungen sind möglich, darum
# nur prüfen, dass keine Tabelle fehlt und keine leer ist, die in der App Zeilen hat.
drop_check
psql_su -d postgres -c "CREATE DATABASE $CHECK_DB TEMPLATE template0"
psql_su -d postgres -c "REVOKE CONNECT, TEMPORARY ON DATABASE $CHECK_DB FROM PUBLIC"
runuser -u postgres -- pg_restore --exit-on-error -d "$CHECK_DB" <"$tmp/$DB.dump"
filled="SELECT c.oid::regclass::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind = 'r' AND n.nspname = 'public'
  AND (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM (SELECT 1 FROM %s LIMIT 1) x',
       c.oid::regclass), false, true, '')))[1]::text::int > 0 ORDER BY 1"
psql_su -d "$DB" -Atc "$filled" >"$tmp/.app"
psql_su -d "$CHECK_DB" -Atc "$filled" >"$tmp/.probe"
[[ -s "$tmp/.probe" ]] || die "Probe-Wiederherstellung ist leer"
missing="$(comm -23 <(sort "$tmp/.app") <(sort "$tmp/.probe"))"
[[ -z "$missing" ]] || die "in der Sicherung fehlen Daten: $missing"
tables="$(wc -l <"$tmp/.probe")"
rm -f "$tmp/.app" "$tmp/.probe"

mv "$tmp" "$target"
find "$BACKUPS" -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime +"$KEEP_DAYS" -exec rm -rf {} +
echo "Sicherung geprüft ($tables Tabellen mit Daten): $target, $(du -sh "$target" | cut -f1)"
