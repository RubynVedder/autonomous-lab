# Betrieb, Oberfläche, Backup, gVisor (2026-11-20)

## Bedienung
| Aufgabe | Befehl |
|---|---|
| Starten (Core-Dienste, Firewall-Check, Control Plane + Oberfläche) | `scripts/start.sh` oder Desktop-Starter (siehe README) |
| Oberfläche | http://127.0.0.1:8900 |
| Stoppen (Control Plane + Lab-Container) | `scripts/stop.sh` |
| Zusätzlich Postgres/Redis stoppen | `scripts/stop.sh --all` |
| Tests (alles / nur Unit) | `scripts/test.sh` / `scripts/test.sh --unit` |
| Backup anlegen / auflisten / prüfen | `scripts/backup.sh create` · `list` · `verify <name>` |
| Wiederherstellen (vorher stoppen!) | `scripts/backup.sh restore <name>` |
Log: `data/control-plane.log` · PID: `data/control-plane.pid`

## Backup & Wiederherstellung
- Inhalt: `pg_dump -Fc` der Lab-Datenbank, Hash-Anker-Datei, `manifest.json` mit SHA-256 jeder Datei und Kettenkopf.
- Ordner `backups/al-<Zeit>/`, Rechte 0700/0600, nicht im Git.
- `restore`: verweigert bei laufender Control Plane oder beschädigtem Backup; sichert vorher den aktuellen Stand; prüft danach Hashkette, Anker und Kettenkopf gegen das Manifest.

## Oberfläche
React + TypeScript + Vite + Tailwind, ausgeliefert von der Control Plane (gleiche Herkunft, nur 127.0.0.1).
Alle 15 Navigationspunkte der Spezifikation vorhanden. Nicht implementierte Module (Live Simulation, Kali Tool Registry, Repository Manager, Scenario Builder, Performance Analytics) sind sichtbar als „n.v.“/„NICHT VERFÜGBAR“ gekennzeichnet – ohne Beispieldaten.
- **Command Center:** Dienste, CPU/RAM/GPU/Platte, Team-Übersicht, Sicherheitsstatus, Protokoll-Integrität
- **Red/Blue Team:** Agenten des Teams · **White Team:** deterministische Kontrollen, Policy- und Sicherheitsereignisse
- **Agent Registry:** anlegen (nur passende Modelle wählbar), Details, Ereignishistorie, löschen
- **Model Registry:** alle Ollama-Modelle, GPU-Budget, im VRAM geladen, Aufrufstatistik
- **Sandbox Control:** Firewall-Zustand, Runtime, Preflight per Knopf (Zone C/A) mit Einzelergebnissen, Netzwerkzonen, Container mit Limits/Profil, nftables-Zähler verworfener Pakete
- **Event Timeline / Audit Logs:** Ereignisse mit Details, Hashkette + Anker prüfen
- **EMERGENCY STOP** immer sichtbar; bei aktivem Not-Aus Banner + „Freigeben (mit Sicherheitsprüfung)“
Browser-Test: `frontend/smoke.sh` rendert alle 15 Ansichten in Chrome und prüft Inhalt + JS-Fehler.

## gVisor (Entscheidung E4, installiert per `scripts/gvisor/install.sh`)
Lab-Container (Agenten, Probes) laufen automatisch unter `runsc`, sobald Docker die Runtime kennt (`AL_CONTAINER_RUNTIME=auto|runc|runsc`). Die Runtime wird nach jedem Start per `docker inspect` zurückgeprüft.

Messungen auf diesem Rechner und die Konsequenzen:
| Befund unter gVisor | Lösung |
|---|---|
| Docker-DNS (127.0.0.11) funktioniert nicht | Lab-Container nutzen IP-Adressen; Zone-A-Proxy läuft bewusst mit runc (muss externe Namen auflösen, führt keinen Agenten-Code aus) |
| Docker `--pids-limit` zählt gVisors eigene Threads; zu knapp → ganze Sandbox stirbt | Host-Limit = max(512, 4×Limit) nur als Schutz für gVisor selbst; Gastprozesse per `RLIMIT_NPROC` (eigener Kern je Sandbox, daher pro Container) – Fork-Bombe endet sauber mit „can't fork“, Container läuft weiter |
| Gast sieht `Seccomp: 0`, `NoNewPrivs: 0` | gVisor-Kern ist die Syscall-Grenze; Probe prüft stattdessen: gVisor-Kern aktiv, Capability-Grenzmenge leer, keine SUID/SGID-Dateien |
| cgroup v1-Darstellung im Gast | Probe liest `memory/memory.limit_in_bytes` |
| `--ulimit nproc` unter runc | NICHT gesetzt: zählt dort pro Host-UID über alle Container |

Neue Probe-Prüfungen (beide Runtimes): `cap_bounding`, `no_suid_files`; `rootfs_readonly` verlangt jetzt ausdrücklich EROFS auf einem dem Agenten gehörenden Verzeichnis des Root-Dateisystems (vorher hätte auch „keine Berechtigung“ gezählt).

Preflight-Ergebnis unter gVisor: Zone C bestanden (6 s), Zone A bestanden (14 s).

## Tests
- Docker-Sicherheitstests laufen für **runc und runsc** (je 10 Tests).
- Gesamt: 86 Unit + 25 Integration + Typprüfung + Browser-Test der 15 Ansichten.
