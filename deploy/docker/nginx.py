"""nginx-Einstellungen im Container ausgeben (auvo-start web).

Regeln wie im Betrieb ohne Docker (deploy/production/nginx.conf und nginx-portal.conf). HTTPS
endet am Proxy davor. Dessen X-Forwarded-For zählt nur, wenn die Anfrage vom Docker-Host selbst
oder aus einer Adresse in AUVO_PROXY kommt.
"""

import ipaddress
import os
import socket
import struct
import sys

ROOT = "/opt/auvo-erp"

COMMON = """
    server_tokens off;
    real_ip_header X-Forwarded-For;
    real_ip_recursive off;
{trusted}

    gzip on;
    gzip_proxied any;
    gzip_types text/css application/javascript image/svg+xml;

    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    # Ersetzt den Header (nicht $proxy_add_x_forwarded_for): die App vertraut ihm
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $auvo_scheme;
    proxy_read_timeout 300s;
"""

MAIN = """
worker_processes 2;
pid /tmp/nginx.pid;
error_log /dev/stderr warn;
events {{ worker_connections 512; }}
http {{
  include /etc/nginx/mime.types;
  default_type application/octet-stream;
  access_log off;
  sendfile on;
  client_body_temp_path /tmp/body;
  proxy_temp_path /tmp/proxy;
  fastcgi_temp_path /tmp/fastcgi;
  uwsgi_temp_path /tmp/uwsgi;
  scgi_temp_path /tmp/scgi;
  # Namen zur Laufzeit auflösen: nach einem Neustart haben die Dienste andere Adressen
  resolver {resolver} valid=10s ipv6=off;
  map $http_x_forwarded_proto $auvo_scheme {{ default http; https https; }}
  # Anmeldung je Absender drosseln: Das Prüfen eines Passworts kostet absichtlich Rechenzeit
  limit_req_zone $binary_remote_addr zone=auvo_auth:10m rate=5r/s;
  limit_req_zone $binary_remote_addr zone=auvo_portal:10m rate=10r/s;

  server {{
    listen 8080;
    root {root}/dist;
    client_max_body_size 60m;
    set $api http://api:8000;
{common}
    location /api/auth/ {{
        client_max_body_size 64k;
        limit_req zone=auvo_auth burst=40 nodelay;
        limit_req_status 429;
        proxy_pass $api;
        add_header Strict-Transport-Security "max-age=15552000" always;
    }}
    # Nur /api geht an die App: /docs und /openapi.json sind nicht erreichbar
    location /api/ {{
        proxy_pass $api;
        add_header Strict-Transport-Security "max-age=15552000" always;
    }}
    # Dateinamen enthalten eine Prüfsumme
    location /assets/ {{
        try_files $uri =404;
        include {root}/nginx-headers.conf;
        add_header Cache-Control "public, max-age=31536000, immutable";
    }}
    location / {{
        try_files $uri /index.html;
        include {root}/nginx-headers.conf;
        add_header Cache-Control "no-cache";
    }}
  }}
{portal}}}
"""

# Eigener Port, eigener Dienst: von hier führt kein Weg zur API oder Oberfläche des ERP
PORTAL = """
  server {{
    listen 8081;
    root {root}/dist-portal;
    client_max_body_size 64k;
    set $portal http://portal:8001;
{common}
    location /api/ {{
        limit_req zone=auvo_portal burst=60 nodelay;
        limit_req_status 429;
        proxy_pass $portal;
        add_header Strict-Transport-Security "max-age=15552000" always;
        add_header X-Robots-Tag "noindex, nofollow" always;
    }}
    location / {{
        try_files $uri /index.html;
        add_header Cache-Control "no-cache";
        # frame-src 'self' → PDF-Vorschau
        add_header Content-Security-Policy "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-src 'self'; object-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'" always;
        add_header Strict-Transport-Security "max-age=15552000" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header X-Frame-Options "DENY" always;
        add_header Referrer-Policy "no-referrer" always;
        add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;
        add_header X-Robots-Tag "noindex, nofollow" always;
    }}
  }}
"""  # noqa: E501 – eine Kopfzeile lässt sich nicht umbrechen


def gateway(table: str) -> str | None:
    """Adresse des Docker-Hosts: Standardroute aus /proc/net/route."""
    for line in table.splitlines()[1:]:
        fields = line.split()
        if len(fields) > 2 and fields[1] == "00000000":
            return socket.inet_ntoa(struct.pack("<L", int(fields[2], 16)))
    return None


def trusted(proxies: str, host: str | None) -> list[str]:
    """Adressen, deren X-Forwarded-For zählt: der Docker-Host und AUVO_PROXY."""
    nets = [ipaddress.ip_network(p) for p in proxies.replace(",", " ").split()]
    if any(n.prefixlen == 0 for n in nets):
        raise ValueError("nicht das ganze Internet")
    return list(dict.fromkeys(([host] if host else []) + [str(n) for n in nets]))


def nameserver(resolv: str) -> str:
    for line in resolv.splitlines():
        if line.startswith("nameserver "):
            address = line.split()[1].partition("%")[0]
            return f"[{address}]" if ":" in address else address
    return "127.0.0.11"


def render(proxies: list[str], resolver: str, portal: bool) -> str:
    lines = "\n".join(f"    set_real_ip_from {p};" for p in proxies)
    common = COMMON.format(trusted=lines)
    return MAIN.format(
        root=ROOT,
        resolver=resolver,
        common=common,
        portal=PORTAL.format(root=ROOT, common=common) if portal else "",
    )


def main() -> None:
    with open("/proc/net/route") as f:
        host = gateway(f.read())
    with open("/etc/resolv.conf") as f:
        dns = nameserver(f.read())
    try:
        proxies = trusted(os.environ.get("AUVO_PROXY", ""), host)
    except ValueError as exc:
        sys.exit(f"Fehler: AUVO_PROXY in der .env ist ungültig: {exc}")
    print(render(proxies, dns, bool(os.environ.get("AUVO_PORTAL_URL"))))


if __name__ == "__main__":
    main()
