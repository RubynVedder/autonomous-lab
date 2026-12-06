#!/bin/bash
# Desktop-Starter: Lab starten, Browser öffnen; bei Fehler Fenster offen lassen
if "$(dirname "$0")/start.sh"; then
  xdg-open http://127.0.0.1:8900 >/dev/null 2>&1 &
  sleep 2
else
  echo; read -rp "Start fehlgeschlagen – Enter zum Schließen …"
fi
