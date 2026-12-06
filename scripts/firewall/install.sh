#!/bin/bash
# Einmalig mit sudo ausführen:  sudo ./scripts/firewall/install.sh
# Installiert das Firewall-Werkzeug root-eigen (nicht im Home → nicht vom User veränderbar),
# eine sudoers-Regel NUR für dieses Werkzeug und einen systemd-Dienst, der die Regeln beim Booten setzt.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
LAB_USER="${SUDO_USER:?Bitte per sudo aus dem eigenen Benutzerkonto starten}"
TOOL=/usr/local/sbin/autonomous-lab-firewall

install -o root -g root -m 0755 "$HERE/autonomous-lab-firewall" "$TOOL"

SUDOERS=/etc/sudoers.d/autonomous-lab
TMP=$(mktemp)
cat > "$TMP" <<EOF
# AUTONOMOUS LAB: ${LAB_USER} darf NUR die drei festen Firewall-Befehle ohne Passwort ausführen.
${LAB_USER} ALL=(root) NOPASSWD: ${TOOL} apply, ${TOOL} lockdown, ${TOOL} status
EOF
visudo -cf "$TMP" >/dev/null
install -o root -g root -m 0440 "$TMP" "$SUDOERS"
rm -f "$TMP"

cat > /etc/systemd/system/autonomous-lab-firewall.service <<EOF
[Unit]
Description=AUTONOMOUS LAB Host-Firewall
After=nftables.service
Before=docker.service

[Service]
Type=oneshot
ExecStart=${TOOL} apply
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now autonomous-lab-firewall.service >/dev/null
"$TOOL" status | head -c 200; echo
echo "Fertig: Firewall aktiv, sudoers-Regel gesetzt, startet beim Booten automatisch."
