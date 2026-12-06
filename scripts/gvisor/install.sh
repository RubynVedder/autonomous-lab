#!/bin/bash
# Entscheidung E4: gVisor (runsc) als zusätzliche Docker-Runtime für Lab-Container.
# Einmalig:  sudo ./scripts/gvisor/install.sh
# Fügt NUR eine weitere Runtime hinzu; Standard-Runtime und laufende Container bleiben unverändert
# (systemctl reload, kein Neustart des Docker-Dienstes).
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten"; exit 1; }
KEY=/usr/share/keyrings/gvisor-archive-keyring.gpg
curl -fsSL https://gvisor.dev/archive.key | gpg --dearmor --yes -o "$KEY"
echo "deb [arch=$(dpkg --print-architecture) signed-by=$KEY] https://storage.googleapis.com/gvisor/releases release main" \
  > /etc/apt/sources.list.d/gvisor.list
apt-get update -qq
apt-get install -y -qq runsc
[ -f /etc/docker/daemon.json ] && cp /etc/docker/daemon.json "/etc/docker/daemon.json.bak-$(date +%Y%m%d%H%M%S)"
runsc install
systemctl reload docker
sleep 2
docker info --format '{{json .Runtimes}}' | grep -q runsc && echo "Fertig: Runtime 'runsc' ist in Docker verfügbar." \
  || { echo "runsc nicht in docker info sichtbar"; exit 1; }
runsc --version | head -1
