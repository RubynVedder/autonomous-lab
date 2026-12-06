#!/bin/bash
# Einmalige Einrichtung (ohne root): Python-Umgebung, Datenbank-Passwort, Oberfläche, optional Desktop-Starter.
#   scripts/setup.sh             Einrichtung
#   scripts/setup.sh --desktop   zusätzlich Starter in ~/.local/share/applications anlegen
set -euo pipefail
cd "$(dirname "$0")/.."
LAB_DIR="$(pwd)"
command -v docker >/dev/null || { echo "✘ Docker fehlt"; exit 1; }
command -v python3 >/dev/null || { echo "✘ Python 3.12+ fehlt"; exit 1; }
echo "▶ Python-Umgebung (.venv)"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[test]"
echo "▶ Datenbank-Passwort (secrets/pg_password, zufällig, nur für dich lesbar)"
mkdir -p secrets data && chmod 700 secrets
[ -s secrets/pg_password ] || { umask 077; python3 -c 'import secrets;print(secrets.token_urlsafe(32))' > secrets/pg_password; }
[ -f .env ] || cp .env.example .env
echo "▶ Oberfläche bauen"
if command -v npm >/dev/null; then
  ( cd frontend && npm ci -s && npm run -s build >/dev/null ) && echo "  ok"
else
  echo "  ⚠ npm (Node 22+) fehlt – API läuft trotzdem, Oberfläche später mit: cd frontend && npm ci && npm run build"
fi
if [ "${1:-}" = "--desktop" ]; then
  mkdir -p ~/.local/share/applications
  sed "s|@LAB_DIR@|$LAB_DIR|g" scripts/autonomous-lab.desktop > ~/.local/share/applications/autonomous-lab.desktop
  echo "▶ Desktop-Starter angelegt"
fi
echo "✔ Einrichtung fertig. Nächste Schritte siehe README (Firewall einrichten, dann scripts/start.sh)."
