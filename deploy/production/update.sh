#!/usr/bin/env bash
# Neue Version in den Betrieb nehmen: bauen, sichern, migrieren, umschalten, prüfen.
#   sudo auvo-erp-update                 neuestes Release
#   sudo auvo-erp-update main            aktueller Stand von main auf GitHub
#   sudo auvo-erp-update <Commit/Tag>    ein bestimmter Stand
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
source "$HERE/lib.sh"
need_root
cd /
[[ -f "$ETC/proxy.conf" ]] || die "noch nicht eingerichtet, zuerst install.sh"
load_conf
exec 9>/run/lock/auvo-erp-update.lock
flock -n 9 || die "es läuft schon ein Update"
dev_user

OLD="$(readlink -f "$BASE/current")"
resolve_ref "${1:-}"
if [[ $# -eq 0 && "$REF" == v* ]]; then
  RUNNING="$(release_version "$OLD")" WANTED="$(version_at "$REF")" MAIN="$(version_at origin/main)"
  if newer "$MAIN" "$WANTED" && newer "$MAIN" "$RUNNING"; then
    echo "Hinweis: main ist schon bei $MAIN, das Release dazu fehlt noch (entsteht kurz nach dem Merge)."
    echo "Trotzdem nehmen: sudo auvo-erp-update main"
  fi
  # ohne Angabe nie auf eine ältere Version
  newer "$WANTED" "$RUNNING" \
    || { echo "Version $RUNNING läuft, das neueste Release ist $WANTED. Nichts zu tun."; exit 0; }
fi

step "Version bauen (der Betrieb läuft weiter)"
build_release "$REF"
[[ "$OLD" != "$RELEASE" ]] || { echo "Diese Version läuft bereits."; exit 0; }

step "Dienste anhalten und sichern"
systemctl stop "${SERVICES[@]}"
"$HERE/backup.sh" || { systemctl start "${SERVICES[@]}"; die "Sicherung fehlgeschlagen, alte Version läuft weiter"; }

step "Datenbank aktualisieren"
if ! migrate "$RELEASE"; then
  systemctl start "${SERVICES[@]}"
  die "Migration fehlgeschlagen, alte Version wieder gestartet. Sicherung: $BACKUPS"
fi

step "Umschalten"
activate_release "$RELEASE"
install_units "$RELEASE"
install_nginx "$RELEASE"
systemctl start "${SERVICES[@]}"
if ! health "$(release_version "$RELEASE")"; then
  journalctl -u auvo-erp-api -n 30 --no-pager >&2
  die "die neue Version antwortet nicht. Zurück: docs/betrieb.md, Abschnitt Zurück zur alten Version (vorher: $OLD)"
fi

if ! portal_health "$(release_version "$RELEASE")"; then
  journalctl -u auvo-erp-portal -n 30 --no-pager >&2
  echo "Achtung: AuVo ERP läuft, aber das Kundenportal antwortet nicht." >&2
fi

# Die drei neuesten Versionen und die vorige behalten
find "$BASE/releases" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' | sort -rn | tail -n +4 \
  | cut -d' ' -f2- | while read -r dir; do
    [[ "$dir" == "$OLD" || "$dir" == "$RELEASE" ]] || rm -rf "$dir"
  done
echo "Fertig."
