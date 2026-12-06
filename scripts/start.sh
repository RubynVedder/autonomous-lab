#!/bin/bash
# AUTONOMOUS LAB starten: Core-Dienste → Firewall-Check → Control Plane (+ Oberfläche) auf 127.0.0.1:8900
set -euo pipefail
cd "$(dirname "$0")/.."
LOG=data/control-plane.log
PIDF=data/control-plane.pid
mkdir -p data
if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then
  echo "Läuft bereits (PID $(cat "$PIDF")) → http://127.0.0.1:8900"; exit 0
fi
if [ ! -f frontend/dist/index.html ]; then
  echo "▶ Oberfläche bauen"
  ( source ~/.nvm/nvm.sh >/dev/null 2>&1; cd frontend && { [ -d node_modules ] || npm ci -s; } && npm run -s build >/dev/null ) \
    || echo "  ⚠ Oberfläche konnte nicht gebaut werden (API läuft trotzdem)"
fi
echo "▶ Postgres + Redis"
docker compose -f docker-compose.core.yml up -d --wait >/dev/null 2>&1 || { echo "✘ Core-Dienste starten nicht"; exit 1; }
echo "▶ Firewall"
if sudo -n /usr/local/sbin/autonomous-lab-firewall status >/dev/null 2>&1; then
  echo "  aktiv (Details: Sandbox-Ansicht)"
else
  echo "  ⚠ nicht verfügbar – Simulationen bleiben gesperrt"
fi
echo "▶ Control Plane"
setsid .venv/bin/python -m autonomous_lab >>"$LOG" 2>&1 < /dev/null &
echo $! > "$PIDF"
for i in $(seq 60); do
  curl -sf -o /dev/null http://127.0.0.1:8900/api/health && { echo "✔ bereit: http://127.0.0.1:8900"; exit 0; }
  kill -0 "$(cat "$PIDF")" 2>/dev/null || { echo "✘ Start fehlgeschlagen, siehe $LOG"; tail -20 "$LOG"; exit 1; }
  sleep 0.5
done
echo "✘ Zeitüberschreitung, siehe $LOG"; exit 1
