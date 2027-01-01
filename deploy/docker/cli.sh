#!/usr/bin/env bash
# Verwaltung im Container, z. B.: docker compose exec api auvo-erp user list
set -euo pipefail
source /opt/auvo-erp/lib.sh
load_env
exec "$PYTHON" -m auvo_erp.cli "$@"
