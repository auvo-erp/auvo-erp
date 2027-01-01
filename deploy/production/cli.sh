#!/usr/bin/env bash
# Verwaltung im Betrieb, z. B.: sudo auvo-erp user list
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/lib.sh"
need_root
case "${1:-}" in
  migrate | purge) APP_PROPS=(-p EnvironmentFile="$ETC/owner.env") ;;
esac
app "$BASE/current" "$@"
