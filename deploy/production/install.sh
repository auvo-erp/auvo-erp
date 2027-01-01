#!/usr/bin/env bash
# AuVo ERP für den Betrieb einrichten. Einmal im eigenen Terminal starten, wiederholbar:
#
#   sudo deploy/production/install.sh --domain erp.example.com --proxy 10.0.0.1 [--ref main]
#
#   --domain  öffentliche Adresse (HTTPS endet auf dem öffentlichen Webserver davor)
#   --proxy   Absender-Adresse, mit der dessen Anfragen hier ankommen (mehrfach möglich)
#   --portal-domain  eigene Adresse des Kundenportals (freiwillig), z. B. kunden.example.com
#   --ref     Stand aus dem Repository, Standard: neuestes Release, `main` für den Stand auf GitHub
#
# Beim erneuten Aufruf gelten für weggelassene Angaben die bisherigen Werte. Das Portal nachrüsten:
#   sudo deploy/production/install.sh --portal-domain kunden.example.com
#
# Die vorhandene Datenbank auvo_erp wird zur Datenbank des Betriebs (gleiche Daten, neue
# Passwörter). Die Entwicklung bekommt eine leere Datenbank auvo_erp_dev, einen eigenen geheimen
# Schlüssel und keinen Zugriff mehr auf den Betrieb. Anleitung: docs/betrieb.md
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
source "$HERE/lib.sh"
SRC="$(readlink -f "$HERE/../..")"
REF="" DOMAIN="" PROXIES="" PORTAL_DOMAIN=""
while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || die "Wert fehlt nach $1"
  case "$1" in
    --domain) DOMAIN="$2" ;;
    --proxy) PROXIES="${PROXIES:+$PROXIES }$2" ;;
    --portal-domain) PORTAL_DOMAIN="$2" ;;
    --ref) REF="$2" ;;
    *) die "unbekannte Option $1" ;;
  esac
  shift 2
done
need_root
cd /
if [[ -f "$ETC/proxy.conf" ]]; then
  old() { (load_conf && printf %s "${!1}"); }
  DOMAIN="${DOMAIN:-$(old DOMAIN)}"
  PROXIES="${PROXIES:-$(old PROXIES)}"
  PORTAL_DOMAIN="${PORTAL_DOMAIN:-$(old PORTAL_DOMAIN)}"
fi
[[ -n "$DOMAIN" && -n "$PROXIES" ]] || die "--domain und --proxy sind nötig (siehe Kopf dieser Datei)"
[[ -e "$SRC/.git" ]] || die "bitte aus dem Repository starten, für Updates: sudo auvo-erp-update"
# shellcheck disable=SC2086
render_nginx "$HERE/nginx.conf" "$DOMAIN" $PROXIES >/dev/null || die "Domain oder Proxy ungültig"
if [[ -n "$PORTAL_DOMAIN" ]]; then
  [[ "$PORTAL_DOMAIN" != "$DOMAIN" ]] || die "Das Kundenportal braucht eine eigene Adresse"
  # shellcheck disable=SC2086
  render_nginx "$HERE/nginx-portal.conf" "$PORTAL_DOMAIN" $PROXIES >/dev/null || die "Adresse des Portals ungültig"
fi
dev_user
DEV_ENV="$DEV_HOME/.auvo-db.env"
DEV_SECRET="$DEV_HOME/.auvo-secret.env"

step "Pakete"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends nginx curl

step "Version bauen (dauert ein paar Minuten, die App läuft weiter)"
resolve_ref "$REF"
build_release "$REF"
[[ -f "$RELEASE/deploy/production/lib.sh" ]] || die "Stand '$REF' enthält das Betriebs-Setup noch nicht"

step "Dienstbenutzer und Ordner"
id auvo-erp >/dev/null 2>&1 \
  || useradd --system --user-group --home-dir /var/lib/auvo-erp --shell /usr/sbin/nologin auvo-erp
install -d -m 700 -o auvo-erp -g auvo-erp /var/lib/auvo-erp
install -d -m 700 "$ETC"
printf 'DOMAIN=%q\nPROXIES=%q\nSRC=%q\nPORTAL_DOMAIN=%q\n' "$DOMAIN" "$PROXIES" "$SRC" "$PORTAL_DOMAIN" \
  >"$ETC/proxy.conf"
load_conf

# Prüfdienst für E-Rechnungen, falls in der Entwicklung eingerichtet
KOSIT="$DEV_HOME/.local/share/auvo-erp/kosit"
if [[ ! -d "$BASE/kosit" && -f "$KOSIT/validator.jar" ]]; then
  cp -RL "$KOSIT" "$BASE/kosit.neu"
  chown -R root:root "$BASE/kosit.neu"
  chmod -R go+rX,go-w "$BASE/kosit.neu"
  mv "$BASE/kosit.neu" "$BASE/kosit"
fi

if [[ ! -f "$ETC/.uebernommen" ]]; then
  step "Entwicklungsdienste anhalten"
  as_dev systemctl --user stop auvo-erp-web auvo-erp-worker auvo-erp-api auvo-erp-audit-purge.timer || true
  if [[ -d "$BASE/kosit" ]]; then
    as_dev systemctl --user disable --now auvo-erp-kosit || true
  fi

  step "Datenbank übernehmen"
  if [[ ! -f "$ETC/owner.env" ]]; then
    # erst neben die Zieldateien schreiben: owner.env ist das Zeichen, dass beide vollständig sind
    install -d -m 700 "$ETC/.neu"
    write_env "$DEV_ENV" "$DEV_SECRET" "$ETC/.neu" "$DOMAIN" "$(pw)" "$(pw)"
    mv "$ETC/.neu/auvo-erp.env" "$ETC/auvo-erp.env"
    mv "$ETC/.neu/owner.env" "$ETC/owner.env"
    rmdir "$ETC/.neu"
  fi
  # vor jeder Änderung sichern (mit dem geheimen Schlüssel in /etc/auvo-erp)
  "$HERE/backup.sh"
  url_pw() { sed -n 's#^[A-Z_]*DATABASE_URL=[^:]*://[^:]*:\([^@]*\)@.*#\1#p' "$1"; }
  sql_production_roles "$(url_pw "$ETC/owner.env")" "$(url_pw "$ETC/auvo-erp.env")" | psql_su -d postgres

  step "Eigene Datenbank für die Entwicklung"
  DEV_PW="$(pw)"
  sql_dev_database "$DEV_PW" | psql_su -d postgres
  where="$(sed -n 's#^MIGRATION_DATABASE_URL=.*@\(.*\)/.*#\1#p' "$ETC/owner.env")"
  umask 077
  printf '# AuVo ERP – Entwicklungsdatenbank (deploy/production/install.sh). Nie ausgeben.\nDATABASE_URL=postgresql+psycopg://auvo_dev:%s@%s/%s\n' \
    "$DEV_PW" "$where" "${DB}_dev" >"$DEV_ENV"
  printf '# AuVo ERP – nur Entwicklung, der Schlüssel des Betriebs liegt in /etc/auvo-erp\nAUVO_SECRET_KEY=%s\n' \
    "$(pw)" >"$DEV_SECRET"
  umask 022
  chown "$DEV:" "$DEV_ENV" "$DEV_SECRET"
  chmod 600 "$DEV_ENV" "$DEV_SECRET"
  touch "$ETC/.uebernommen"
else
  step "Sicherung"
  "$HERE/backup.sh"
fi
sed -i "s#^AUVO_PUBLIC_URL=.*#AUVO_PUBLIC_URL=https://$DOMAIN#" "$ETC/auvo-erp.env"
sed -i '/^AUVO_PORTAL_URL=/d' "$ETC/auvo-erp.env"
[[ -z "$PORTAL_DOMAIN" ]] || echo "AUVO_PORTAL_URL=https://$PORTAL_DOMAIN" >>"$ETC/auvo-erp.env"

step "Datenbank aktualisieren"
systemctl stop "${SERVICES[@]}" 2>/dev/null || true
migrate "$RELEASE"

step "Dienste starten"
activate_release "$RELEASE"
install_units "$RELEASE"
install_nginx "$RELEASE"
ln -sfn "$BASE/current/deploy/production/update.sh" /usr/local/sbin/auvo-erp-update
ln -sfn "$BASE/current/deploy/production/cli.sh" /usr/local/sbin/auvo-erp
[[ -d "$BASE/kosit" ]] && systemctl enable -q --now auvo-erp-kosit
systemctl enable -q --now "${SERVICES[@]}" auvo-erp-purge.timer auvo-erp-backup.timer
if ! health "$(release_version "$RELEASE")"; then
  journalctl -u auvo-erp-api -n 30 --no-pager >&2
  die "die App antwortet nicht, siehe Meldungen oben"
fi
if ! portal_health "$(release_version "$RELEASE")"; then
  journalctl -u auvo-erp-portal -n 30 --no-pager >&2
  die "das Kundenportal antwortet nicht, siehe Meldungen oben"
fi

step "Entwicklung mit der leeren Datenbank starten"
# scheitert hier etwas, läuft der Betrieb trotzdem
if as_dev bash -c 'cd "$1/backend" && uv run --no-sync auvo-erp migrate' _ "$SRC"; then
  as_dev systemctl --user start auvo-erp-api auvo-erp-web auvo-erp-worker auvo-erp-audit-purge.timer \
    || echo "Entwicklungsdienste bitte von Hand starten."
else
  echo "Entwicklungsdatenbank bitte von Hand migrieren (auvo-erp migrate)."
fi

cat <<TXT

Der Betrieb läuft auf Port 80.
Vor dem Freischalten testen (auf dem eigenen Rechner):
  ssh -N -L 5180:127.0.0.1:80 $DEV@<Adresse dieses Rechners>    dann http://localhost:5180
Danach den öffentlichen Webserver für $DOMAIN einrichten: docs/betrieb.md
TXT
