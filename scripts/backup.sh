#!/bin/bash
# Backup erstellen/auflisten/prüfen/wiederherstellen. Siehe: scripts/backup.sh help
cd "$(dirname "$0")/.." && exec .venv/bin/python -m autonomous_lab.backup "$@"
