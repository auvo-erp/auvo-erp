# AuVo ERP als Docker-Image: Kern, alle Module, Oberfläche, Kundenportal, nginx und LibreOffice.
# Bauen im Wurzelordner des Repositorys (GitHub baut es bei jedem Release):
#   docker build -f deploy/docker/Dockerfile -t auvo-erp .
#   docker build -f deploy/docker/Dockerfile --target kosit -t auvo-erp-kosit .
# Starten: deploy/docker/compose.yaml, Anleitung: docs/docker.md

FROM debian:trixie-slim AS base
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=Europe/Berlin

FROM ghcr.io/astral-sh/uv:0.13.12 AS uv

FROM base AS python
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /build
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY backend backend
COPY modules modules
ENV UV_PROJECT_ENVIRONMENT=/opt/auvo-erp/.venv UV_PYTHON=/usr/bin/python3 \
    UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
RUN uv sync -q --frozen --no-dev --no-editable
# Frontend-Teile der Module; die Datenbankadresse wird nur gelesen, nicht benutzt
RUN mkdir /module-frontends && DATABASE_URL=postgresql+psycopg://niemand@localhost/leer \
    /opt/auvo-erp/.venv/bin/python -m auvo_erp.cli modules frontend --target /module-frontends

FROM node:26-trixie-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
COPY --from=python /module-frontends/ src/modules/
RUN npm run build

# Prüfdienst für E-Rechnungen (KoSIT), eigenes Image
FROM base AS kosit-laden
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl unzip
COPY modules/rechnungen/scripts/kosit-install.sh /tmp/
RUN bash /tmp/kosit-install.sh /opt/kosit && rm /opt/kosit/*.zip && chmod -R go+rX /opt/kosit

FROM base AS kosit
LABEL org.opencontainers.image.source=https://github.com/auvo-erp/auvo-erp \
      org.opencontainers.image.description="KoSIT-Validator für AuVo ERP"
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-21-jre-headless curl \
    && rm -rf /var/lib/apt/lists/*
COPY --from=kosit-laden /opt/kosit /opt/kosit
WORKDIR /opt/kosit
USER 10001:10001
EXPOSE 8081
CMD ["java", "-Xmx768m", "-jar", "validator.jar", "-s", "config/scenarios.xml", "-r", "config", \
     "-D", "-G", "-H", "0.0.0.0", "-P", "8081"]

# Letzte Stufe: das eigentliche Image
FROM base AS auvo-erp
LABEL org.opencontainers.image.source=https://github.com/auvo-erp/auvo-erp \
      org.opencontainers.image.licenses=GPL-3.0-or-later \
      org.opencontainers.image.description="AuVo ERP für kleine Unternehmen in Deutschland"
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 tzdata ca-certificates curl nginx postgresql-client-17 \
      libreoffice-writer-nogui fonts-liberation \
    && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/* \
    && groupadd -g 10001 auvo && useradd -u 10001 -g 10001 -d /tmp -M -s /usr/sbin/nologin auvo
COPY LICENSE /opt/auvo-erp/LICENSE
COPY --from=python /opt/auvo-erp/.venv /opt/auvo-erp/.venv
COPY --from=frontend /build/frontend/dist /opt/auvo-erp/dist
COPY --from=frontend /build/frontend/dist-portal /opt/auvo-erp/dist-portal
COPY deploy/production/nginx-headers.conf deploy/docker/nginx.py deploy/docker/lib.sh /opt/auvo-erp/
COPY --chmod=755 deploy/docker/start.sh /usr/local/bin/auvo-start
COPY --chmod=755 deploy/docker/cli.sh /usr/local/bin/auvo-erp
WORKDIR /tmp
USER 10001:10001
ENTRYPOINT ["/usr/local/bin/auvo-start"]
