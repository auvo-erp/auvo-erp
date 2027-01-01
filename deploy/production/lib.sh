# Gemeinsame Funktionen für install.sh, update.sh und backup.sh (wird eingebunden, nicht gestartet)
# shellcheck shell=bash
BASE=/opt/auvo-erp
ETC=/etc/auvo-erp
BACKUPS=/var/backups/auvo-erp
DB=auvo_erp
SERVICES=(auvo-erp-api auvo-erp-worker)

die() { echo "Fehler: $*" >&2; exit 1; }
step() { printf '\n== %s\n' "$*"; }
# proxy.conf lesen; mit Portal gehört dessen Dienst zu SERVICES
load_conf() {
  PORTAL_DOMAIN=""
  # shellcheck source=/dev/null
  source "$ETC/proxy.conf"
  SERVICES=(auvo-erp-api auvo-erp-worker)
  [[ -z "$PORTAL_DOMAIN" ]] || SERVICES+=(auvo-erp-portal)
}
need_root() { [[ $EUID -eq 0 ]] || die "bitte mit sudo starten"; }
psql_su() { runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 "$@"; }
pw() { python3 -c 'import secrets; print(secrets.token_hex(24))'; }

# Benutzer, dem das Entwicklungs-Repository gehört: baut die Version (Node, uv, GitHub-Zugang)
dev_user() {
  DEV="$(stat -c %U "$SRC")"
  [[ "$DEV" != root ]] || die "das Repository $SRC gehört root, erwartet wird ein normaler Benutzer"
  DEV_HOME="$(getent passwd "$DEV" | cut -d: -f6)"
  DEV_PATH="$DEV_HOME/.local/bin:$DEV_HOME/.local/share/fnm/aliases/default/bin:/usr/local/bin:/usr/bin:/bin"
}
as_dev() {
  runuser -u "$DEV" -- env -i HOME="$DEV_HOME" USER="$DEV" LOGNAME="$DEV" LANG="${LANG:-C.UTF-8}" \
    PATH="$DEV_PATH" XDG_RUNTIME_DIR="/run/user/$(id -u "$DEV")" "$@"
}

# Stand aus dem Repository bestimmen; setzt REF. Ohne Angabe das neueste Release, `main` ist der
# Stand auf GitHub (nicht der lokale Branch), sonst Commit oder Tag.
resolve_ref() {
  as_dev git -C "$SRC" fetch -q --force --tags origin || die "git fetch fehlgeschlagen"
  case "${1:-}" in
    main) REF=origin/main ;;
    "")
      REF="$(as_dev git -C "$SRC" for-each-ref --count=1 --sort=-version:refname \
        --merged=origin/main --format='%(refname:short)' 'refs/tags/v[0-9]*')"
      [[ -n "$REF" ]] || { echo "Noch kein Release vorhanden, nehme main."; REF=origin/main; }
      ;;
    *) REF="$1" ;;
  esac
}
version_at() {
  as_dev git -C "$SRC" show "$1:pyproject.toml" | sed -n 's/^version = "\(.*\)"/\1/p'
}
# Ist Version $1 neuer als $2?
newer() { [[ "$1" != "$2" && "$(printf '%s\n' "$1" "$2" | sort -V | tail -n 1)" == "$1" ]]; }

# Version aus dem Repository nach $BASE/releases bauen (vorher resolve_ref); setzt RELEASE
build_release() {
  local ref="$1" commit version
  commit="$(as_dev git -C "$SRC" rev-parse --verify -q --short=10 "$ref^{commit}")" \
    || die "Stand '$ref' nicht gefunden"
  version="$(version_at "$commit")"
  RELEASE="$BASE/releases/$version-$commit"
  if [[ -f "$RELEASE/.fertig" ]]; then
    echo "Version $version ($commit) ist schon gebaut."
    return
  fi
  echo "Baue Version $version ($commit) …"
  rm -rf "${RELEASE:?}"
  install -d -m 755 "$BASE" "$BASE/releases"
  install -d -m 755 -o "$DEV" "$RELEASE"
  # als normaler Benutzer bauen, danach gehört alles root: die App kann ihren Code nicht ändern
  # shellcheck disable=SC2016
  as_dev bash -euo pipefail -c '
    git -C "$1" archive "$2" | tar -x -C "$3"
    cd "$3"
    UV_LINK_MODE=copy uv sync -q --frozen --no-dev --no-editable --python /usr/bin/python3
    # nur zum Laden der Einstellungen, es wird keine Verbindung aufgebaut
    DATABASE_URL=postgresql+psycopg://niemand@localhost/leer \
      .venv/bin/python -m auvo_erp.cli modules frontend --target frontend/src/modules
    cd frontend
    npm ci --no-audit --no-fund --loglevel=error
    npm run --silent build >build.log 2>&1 || { tail -30 build.log; exit 1; }
    rm -rf node_modules build.log
  ' _ "$SRC" "$commit" "$RELEASE" || die "Bauen fehlgeschlagen, am Betrieb wurde nichts geändert"
  [[ -f "$RELEASE/frontend/dist/index.html" ]] || die "Frontend fehlt nach dem Bauen"
  [[ ! -d "$RELEASE/frontend/portal" || -f "$RELEASE/frontend/dist-portal/index.html" ]] \
    || die "Kundenportal fehlt nach dem Bauen"
  chown -R -h root:root "$RELEASE"
  chmod -R go+rX,go-w "$RELEASE"
  touch "$RELEASE/.fertig"
}

activate_release() {
  ln -sfn "$1" "$BASE/.current.neu"
  mv -T "$BASE/.current.neu" "$BASE/current"
}

# auvo-erp als Dienstbenutzer ausführen; Zugangsdaten nur über EnvironmentFile, nie als Argument
app() {
  local release="$1" mode=(--pipe); shift
  [[ -t 0 && -t 1 ]] && mode=(--pty)
  systemd-run --quiet --collect --wait "${mode[@]}" -p User=auvo-erp \
    -p WorkingDirectory=/var/lib/auvo-erp -p EnvironmentFile="$ETC/auvo-erp.env" \
    "${APP_PROPS[@]}" "$release/.venv/bin/python" -m auvo_erp.cli "$@"
}
migrate() {
  local APP_PROPS=(-p EnvironmentFile="$ETC/owner.env")
  app "$1" migrate
}
APP_PROPS=()

# Antwortet die App über nginx, mit Datenbank und in der erwarteten Version?
health() {
  local expected="$1" answer=""
  for _ in $(seq 30); do
    answer="$(curl -fsS -m 5 http://127.0.0.1/api/health 2>/dev/null || true)"
    if python3 - "$answer" "$expected" <<'PY'
import json
import sys

try:
    data = json.loads(sys.argv[1])
except ValueError:
    sys.exit(1)
sys.exit(not (data.get("status") == "ok" and data.get("version") == sys.argv[2]))
PY
    then
      curl -fsS -m 5 http://127.0.0.1/ | grep -q '<div id="root">' || return 1
      echo "App antwortet: Version $expected, Datenbank erreichbar."
      return 0
    fi
    sleep 1
  done
  echo "Letzte Antwort: ${answer:-keine}" >&2
  return 1
}
# Antwortet das Kundenportal, mit seiner eigenen Seite und ohne Zugang zum ERP?
portal_health() {
  local expected="$1" url=http://127.0.0.1 host="Host: $PORTAL_DOMAIN"
  [[ -n "$PORTAL_DOMAIN" ]] || return 0
  for _ in $(seq 30); do
    if curl -fsS -m 5 -H "$host" "$url/api/health" 2>/dev/null | grep -qF "\"$expected\""; then
      curl -fsS -m 5 -H "$host" "$url/" | grep -q '<title>Kundenportal</title>' || return 1
      [[ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "$host" "$url/api/auth/me")" == 404 ]] || return 1
      echo "Kundenportal antwortet."
      return 0
    fi
    sleep 1
  done
  return 1
}
release_version() { basename "$1" | sed 's/-[0-9a-f]*$//'; }

install_units() {
  install -m 644 "$1"/deploy/production/systemd/* /etc/systemd/system/
  systemctl daemon-reload
}

# nginx-Vorlage füllen: Datei, Domain, vertraute Adressen
render_nginx() {
  python3 - "$@" <<'PY'
import ipaddress
import re
import sys

template, domain, *proxies = sys.argv[1:]
if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
    sys.exit(f"Ungültige Domain: {domain}")
nets = [ipaddress.ip_network(p) for p in proxies]
if any(n.prefixlen == 0 for n in nets) or not nets:
    sys.exit("Mindestens eine Adresse des Proxys angeben, nicht das ganze Internet")
text = open(template, encoding="utf-8").read()
text = text.replace("@TRUSTED@", "\n".join(f"    {n} 1;" for n in nets))
text = text.replace("@REALIP@", "\n".join(f"    set_real_ip_from {n};" for n in nets))
text = text.replace("https://@DOMAIN@", f"https://{domain}")
print(text.replace("server_name @DOMAIN@;", f"server_name {domain};"), end="")
PY
}
install_nginx() {
  local dir="$1/deploy/production" new
  load_conf
  new="$(mktemp)"
  # shellcheck disable=SC2086
  render_nginx "$dir/nginx.conf" "$DOMAIN" $PROXIES >"$new" || die "nginx-Einstellungen ungültig"
  install -m 644 "$dir/nginx-headers.conf" /etc/nginx/snippets/auvo-erp-headers.conf
  install -m 644 "$new" /etc/nginx/sites-available/auvo-erp
  rm -f "$new" /etc/nginx/sites-enabled/default
  ln -sfn ../sites-available/auvo-erp /etc/nginx/sites-enabled/auvo-erp
  if [[ -n "$PORTAL_DOMAIN" && -f "$dir/nginx-portal.conf" ]]; then
    new="$(mktemp)"
    # shellcheck disable=SC2086
    render_nginx "$dir/nginx-portal.conf" "$PORTAL_DOMAIN" $PROXIES >"$new" || die "nginx-Einstellungen ungültig"
    install -m 644 "$new" /etc/nginx/sites-available/auvo-erp-portal
    rm -f "$new"
    ln -sfn ../sites-available/auvo-erp-portal /etc/nginx/sites-enabled/auvo-erp-portal
  else
    rm -f /etc/nginx/sites-enabled/auvo-erp-portal
  fi
  nginx -t -q || die "nginx lehnt die Einstellungen ab"
  systemctl enable -q nginx
  systemctl restart nginx
}

# SQL für den Wechsel; Passwörter gehen über die Standardeingabe, nie als Argument
sql_production_roles() {  # Passwort auvo, Passwort auvo_app
  cat <<SQL
ALTER ROLE auvo WITH LOGIN PASSWORD '$1';
ALTER ROLE auvo_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '$2';
REVOKE CONNECT, TEMPORARY ON DATABASE $DB FROM PUBLIC;
GRANT CONNECT ON DATABASE $DB TO auvo, auvo_app;
SQL
}
sql_dev_database() {  # Passwort auvo_dev
  cat <<SQL
SELECT 'CREATE ROLE auvo_dev' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'auvo_dev') \gexec
ALTER ROLE auvo_dev WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '$1';
SELECT 'CREATE DATABASE ${DB}_dev OWNER auvo_dev'
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '${DB}_dev') \gexec
REVOKE CONNECT, TEMPORARY ON DATABASE ${DB}_dev FROM PUBLIC;
GRANT CONNECT ON DATABASE ${DB}_dev TO auvo_dev;
\connect ${DB}_dev
ALTER SCHEMA public OWNER TO auvo_dev;
SQL
}

# Zugangsdateien des Betriebs aus denen der Entwicklung: Datei .auvo-db.env, .auvo-secret.env,
# Zielordner, Domain, Passwort auvo, Passwort auvo_app. Übernimmt AUVO_SECRET_KEY und weitere
# AUVO_-Einstellungen.
write_env() {
  python3 - "$1" "$2" "$3" "$4" "$DB" 3<<<"$5"$'\n'"$6" <<'PY'
import os
import sys
from urllib.parse import urlsplit

db_env, secret_env, target, domain, db = sys.argv[1:]
owner_pw, app_pw = os.fdopen(3).read().split()
values = {}
for path in (db_env, secret_env):
    for line in open(path, encoding="utf-8"):
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#"):
            values[key.removeprefix("export ").strip()] = value.strip()
if not values.get("AUVO_SECRET_KEY"):
    sys.exit("AUVO_SECRET_KEY fehlt")
url = urlsplit((values.get("MIGRATION_DATABASE_URL") or values["DATABASE_URL"]).strip("\"'"))
where = f"{url.hostname or 'localhost'}:{url.port or 5432}/{db}"
skip = {
    "AUVO_PUBLIC_URL", "AUVO_PORTAL_URL", "AUVO_PORTAL_DIST", "AUVO_COOKIE_SECURE", "AUVO_DEBUG",
    "AUVO_DATABASE_URL", "AUVO_MIGRATION_DATABASE_URL", "AUVO_TEST_DATABASE_URL",
}
keep = {k: v for k, v in values.items() if k.startswith("AUVO_") and k not in skip}
for key, value in keep.items():
    if value.strip("\"'").startswith("/home/"):
        print(f"Achtung: {key} zeigt nach /home, darauf hat der Betrieb keinen Zugriff")
files = {
    "auvo-erp.env": {
        "DATABASE_URL": f"postgresql+psycopg://auvo_app:{app_pw}@{where}",
        "AUVO_PUBLIC_URL": f"https://{domain}",
        **keep,
    },
    "owner.env": {"MIGRATION_DATABASE_URL": f"postgresql+psycopg://auvo:{owner_pw}@{where}"},
}
for name, content in files.items():
    fd = os.open(os.path.join(target, name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("# AuVo ERP, Betrieb. Nie weitergeben.\n")
        f.writelines(f"{k}={v}\n" for k, v in content.items())
PY
}
