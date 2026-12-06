#!/bin/bash
# Phase 8: eigenes, strengeres AppArmor-Profil für Lab-Container laden.
# Einmalig mit sudo:  sudo ./scripts/apparmor/install.sh
#
# Sicherheitsnetz: Das Profil wird geladen UND in einem Wegwerf-Container geprüft (Rauchtest). Scheitert
# der Test, macht sich das Skript selbst rückgängig (Profil entladen + Datei entfernen), damit ein
# fehlerhaftes Profil NIE den Laborbetrieb blockiert. Das Lab nutzt das Profil ohnehin nur, wenn es
# nachweislich ladbar ist, sonst automatisch docker-default.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten: sudo $0"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_PROFILE="$(cd "$HERE/../.." && pwd)/security/apparmor/autonomous-lab-agent"
NAME=autonomous-lab-agent
DEST="/etc/apparmor.d/$NAME"
IMAGE="autonomous-lab/agent-tools:0.5"

command -v apparmor_parser >/dev/null || { echo "apparmor_parser fehlt (Paket apparmor)"; exit 1; }
[ -r /sys/module/apparmor/parameters/enabled ] && [ "$(cat /sys/module/apparmor/parameters/enabled)" = Y ] \
  || { echo "AppArmor ist im Kernel nicht aktiv"; exit 1; }
[ -f "$REPO_PROFILE" ] || { echo "Profil nicht gefunden: $REPO_PROFILE"; exit 1; }

echo "▶ Profil nach $DEST kopieren und laden"
install -o root -g root -m 0644 "$REPO_PROFILE" "$DEST"
apparmor_parser -r -W "$DEST"

cleanup_fail() {
  echo "✘ Rauchtest fehlgeschlagen – mache rückgängig"
  apparmor_parser -R "$DEST" 2>/dev/null || true
  rm -f "$DEST"
  echo "  Profil entladen und entfernt. Das Lab läuft weiter mit docker-default."
  exit 1
}

echo "▶ Rauchtest im Wegwerf-Container ($IMAGE)"
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "  ⚠ Werkzeug-Image $IMAGE fehlt – bitte zuerst das Lab einmal starten (baut die Images)."
  cleanup_fail
fi
# Lesen/Ausführen muss gehen, Schreiben in /work muss gehen, Schreiben außerhalb (hier via read-only Root
# ohnehin blockiert) darf nicht gehen; nmap/curl müssen startfähig sein.
SMOKE=$(docker run --rm --network none --read-only \
  --security-opt "apparmor=$NAME" --security-opt no-new-privileges:true \
  --cap-drop ALL --user 10001:10001 \
  --tmpfs /work:rw,size=16m,uid=10001 --tmpfs /tmp:rw,size=8m \
  "$IMAGE" sh -c '
    set -e
    echo ok > /work/x && [ "$(cat /work/x)" = ok ] || { echo FAIL_WORK; exit 1; }
    nmap --version >/dev/null 2>&1 || { echo FAIL_NMAP; exit 1; }
    curl --version >/dev/null 2>&1 || { echo FAIL_CURL; exit 1; }
    python3 -c "print(1)" >/dev/null 2>&1 || { echo FAIL_PY; exit 1; }
    echo SMOKE_OK
  ' 2>/dev/null) || cleanup_fail
echo "  $SMOKE"
[ "$SMOKE" = SMOKE_OK ] || cleanup_fail

# Prüfen, dass Docker das Profil auch wirklich zuweist (nicht docker-default).
PROF=$(docker run --rm --security-opt "apparmor=$NAME" --user 10001:10001 "$IMAGE" \
         sh -c 'cat /proc/self/attr/current 2>/dev/null' 2>/dev/null | head -1 || true)
echo "  aktives Profil im Container: ${PROF:-unbekannt}"
case "$PROF" in
  *"$NAME"*) : ;;
  *) echo "  ✘ Container läuft nicht unter $NAME"; cleanup_fail ;;
esac

echo "✔ Fertig: Profil '$NAME' geladen und geprüft. Das Lab nutzt es ab dem nächsten Start automatisch."
echo "  Kontrolle: sudo aa-status | grep $NAME"
