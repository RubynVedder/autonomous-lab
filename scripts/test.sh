#!/bin/bash
# Komplette Testsuite. Exit-Code ≠ 0 bei jedem Fehler.
#   scripts/test.sh          alles (Unit, Integration mit Postgres/Ollama/Docker/Firewall, Oberfläche)
#   scripts/test.sh --unit   nur ohne externe Dienste
set -uo pipefail
cd "$(dirname "$0")/.."
rc=0
if [ "${1:-}" = "--unit" ]; then
  .venv/bin/pytest -q -m "not integration" || rc=1
else
  .venv/bin/pytest -q || rc=1
fi
( source ~/.nvm/nvm.sh >/dev/null 2>&1; cd frontend && npm run -s typecheck ) || { echo "✘ Typprüfung Oberfläche"; rc=1; }
if [ "${1:-}" != "--unit" ] && curl -sf -o /dev/null http://127.0.0.1:8900/api/health; then
  frontend/smoke.sh >/dev/null || { echo "✘ Browser-Test Oberfläche"; rc=1; }
fi
[ $rc = 0 ] && echo "✔ alle Tests grün" || echo "✘ Tests fehlgeschlagen"
exit $rc
