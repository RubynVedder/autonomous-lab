#!/bin/bash
# AUTONOMOUS LAB stoppen. Lab-Container werden entfernt; mit --all auch Postgres/Redis.
set -uo pipefail
cd "$(dirname "$0")/.."
PIDF=data/control-plane.pid
if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then
  kill "$(cat "$PIDF")"; for i in $(seq 20); do kill -0 "$(cat "$PIDF")" 2>/dev/null || break; sleep 0.5; done
  kill -0 "$(cat "$PIDF")" 2>/dev/null && kill -9 "$(cat "$PIDF")"
  echo "✔ Control Plane gestoppt"
else
  echo "Control Plane lief nicht"
fi
rm -f "$PIDF"
ids=$(docker ps -aq --filter label=al.managed=true)
[ -n "$ids" ] && docker rm -f $ids >/dev/null && echo "✔ Lab-Container entfernt"
if [ "${1:-}" = "--all" ]; then
  docker compose -f docker-compose.core.yml down >/dev/null 2>&1 && echo "✔ Postgres + Redis gestoppt (Daten bleiben erhalten)"
fi
