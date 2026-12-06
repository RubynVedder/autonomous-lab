# Phase 3 – Sandbox (abgeschlossen 2026-11-20)

## Bausteine
| Teil | Datei | Aufgabe |
|---|---|---|
| Härtungsprofil | `sandbox/hardening.py` | feste Docker-Optionen + Rückprüfung von 26 Eigenschaften per `docker inspect` |
| Firewall-Client | `sandbox/firewall.py` | prüft: Werkzeug root-eigen, identisch mit Repo, alle 15 Regeln live vorhanden, kein Lockdown |
| Sandbox Manager | `sandbox/manager.py` | Netze, Container, Preflight A/C, Simulationsstart, Teardown, Not-Aus |
| Probe | `images/agent-base/probe.py` | läuft im Container und versucht aktiv auszubrechen |
| Proxy | `images/repo-proxy/` | tinyproxy, nur CONNECT :443 zu 4 GitHub-Domains |
| Host-Firewall | `scripts/firewall/` | nftables-Tabellen `inet autonomous_lab` (+ `_lockdown`), systemd, sudoers |

## Härtungsprofil (jeder Lab-Container)
nicht privilegiert · `cap_drop ALL` (erlaubt höchstens NET_RAW/NET_BIND_SERVICE) · `no-new-privileges` · AppArmor `docker-default` · seccomp Standard · read-only Root · tmpfs `/tmp` (noexec) und `/work` (eigenes, 0700) · Prozesslimit · RAM = RAM+Swap · CPU-Limit · `nofile`/`core`-Ulimits · UID 10001 · keine Volumes, Binds, Ports, Geräte/GPU · IPC privat · nur das vorgesehene Netz.

## Netzwerkzonen
| Zone | Netz / Bridge | Regel |
|---|---|---|
| A intern | `al-zone-a-int` / `alza-int` (internal) | Worker erreichen nur den Proxy |
| A Ausgang | `al-zone-a-egr` / `alza-egr` | nur der Proxy: TCP 443 öffentlich, DNS nur 9.9.9.9/1.1.1.1, kein LAN |
| B Build | `--network none` | kein Netz |
| C Simulation | `al-sim-<id>` / `alzc-<id>` (internal) | nur innerhalb der eigenen Bridge |
Alle `alz*`-Bridges: Eingang zum Host verworfen, kein IPv6.

## Preflight (Pflicht vor jedem Simulationsstart)
- Firewall-Status (siehe oben)
- Probe in Wegwerf-Netz: Positivkontrolle zum Nachbarn **muss** klappen; Host-Gateway und alle Host-IPs × 12 Ports, Router, Internet TCP/UDP, externe DNS **müssen** blockiert sein
- Selbstprüfung im Container: UID, Capabilities, NoNewPrivs, seccomp, read-only, kein Docker-Socket, cgroup-Limits, keine Host-Mounts
- Trennung der Agentenverzeichnisse, keine Rechteausweitung (`su`)
- Zone A zusätzlich: Proxy lässt github.com durch, sperrt example.com und Port 22; Ausgang nur 443/DNS

„blocked“ zählt nur bei Timeout/unreachable. „connection refused“ heißt: der Host hat geantwortet → **Fehler**.

## Messergebnis auf diesem Rechner
| | ohne Firewall | mit Firewall |
|---|---|---|
| Zone C Preflight | FAIL (Host-Ollama :11434 offen, 7 Host-Ports antworten) | PASS (6 s) |
| Zone A Preflight | FAIL (Router, Open WebUI, Ollama, HTTP, fremde DNS erreichbar) | PASS (14 s) |
| Simulationsstart | verweigert (HTTP 412) | erlaubt |

## Not-Aus (§14)
`POST /api/emergency-stop`: 1. Scheduler hält an · 2. Firewall-Lockdown · 3. alle `al.managed`-Container per SIGKILL · 4. Lab-Netze getrennt · 5. Hash-Anker in `data/event-anchors.jsonl` · 6. Zustand `EMERGENCY_STOP` in der DB → bleibt nach Neustart bestehen.
`POST /api/emergency-stop/reset`: Kette + Anker prüfen → Lockdown aufheben → Preflight → nur bei Erfolg weiter, sonst sofort wieder dicht.
Core-Dienste (`al-postgres`, `al-redis`) laufen weiter, damit Ereignisse gesichert werden.

## Ehrliche Grenzen
- Docker teilt den Kernel mit dem Host. → Seit 2026-11-20 laufen Lab-Container unter gVisor, siehe `06-BETRIEB-OBERFLAECHE-GVISOR.md`.
- AppArmor: Docker-Standardprofil, kein eigenes (Phase 8).
- ext4 → keine Plattenquote pro Container; begrenzt über read-only Root + tmpfs-Größen.
- Nicht-root + `no-new-privileges` ⇒ NET_RAW wirkt nicht über Datei-Capabilities. nmap läuft in Phase 4 daher zunächst als Connect-Scan (`-sT`).
- (Nachtrag) nftables-Zähler werden in der Oberfläche angezeigt.
- Die API hat noch keine Anmeldung (nur 127.0.0.1; Lab-Container erreichen sie nachweislich nicht).

## API (neu)
`GET /api/sandbox/status` · `POST /api/sandbox/preflight?zone=C|A` · `POST /api/sandbox/simulations/{id}/start` · `POST /api/sandbox/simulations/{id}/teardown`

## Tests
97 Tests (83 Unit, 14 Integration), 10 Durchläufe grün mit aktiver Firewall; der Zweig ohne Firewall (Preflight muss scheitern) wurde vorher ebenfalls grün getestet.
