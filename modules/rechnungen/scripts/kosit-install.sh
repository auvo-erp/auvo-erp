#!/usr/bin/env bash
# KoSIT-Validator und Prüfkonfiguration XRechnung herunterladen und Prüfsummen prüfen.
# Aufruf: scripts/kosit-install.sh [Zielordner]   (Standard: ~/.local/share/auvo-erp/kosit)
# Wiederholbar; neue Versionen hier eintragen (Version, Datei, SHA-256 aus dem GitHub-Release).
set -euo pipefail

VALIDATOR_VERSION="1.6.3"
VALIDATOR_SHA256="799e64befca97d4080e03608c80b85dd5a5ecc5f4ae4f35d1116ec2855b9a7c9"
CONFIG_RELEASE="v2026-08-31"
CONFIG_FILE="xrechnung-3.0.2-validator-configuration-2026-08-31.zip"
CONFIG_SHA256="2530cd107c414511c5d0462ec10f886910395abfca820db82e83d70bf01221a8"

TARGET="${1:-$HOME/.local/share/auvo-erp/kosit}"
mkdir -p "$TARGET"
cd "$TARGET"

fetch() {  # url datei sha256
  if [ -f "$2" ] && echo "$3  $2" | sha256sum -c --quiet - 2>/dev/null; then
    return
  fi
  curl -fsSL -o "$2.part" "$1"
  echo "$3  $2.part" | sha256sum -c --quiet -
  mv "$2.part" "$2"
}

fetch "https://github.com/itplr-kosit/validator/releases/download/v${VALIDATOR_VERSION}/validator-${VALIDATOR_VERSION}-standalone.jar" \
  "validator-${VALIDATOR_VERSION}-standalone.jar" "$VALIDATOR_SHA256"
fetch "https://github.com/itplr-kosit/validator-configuration-xrechnung/releases/download/${CONFIG_RELEASE}/${CONFIG_FILE}" \
  "$CONFIG_FILE" "$CONFIG_SHA256"

rm -rf config.new
mkdir config.new
unzip -q "$CONFIG_FILE" -d config.new
rm -rf config
mv config.new config
ln -sf "validator-${VALIDATOR_VERSION}-standalone.jar" validator.jar
echo "KoSIT-Validator ${VALIDATOR_VERSION} mit ${CONFIG_FILE} in ${TARGET}"
