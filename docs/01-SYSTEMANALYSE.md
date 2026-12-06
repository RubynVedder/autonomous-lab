# Phase 1 – Systemanalyse & Voraussetzungen

Vor dem Bau wurde das Zielsystem geprüft. Für einen Nachbau gilt:

## Voraussetzungen
| Punkt | Empfehlung |
|---|---|
| OS | Linux mit cgroup v2, AppArmor + seccomp (getestet: Ubuntu 26.04) |
| CPU / RAM | ≥ 8 Kerne, ≥ 16 GiB RAM (Modelle + Container parallel) |
| GPU | NVIDIA mit ≥ 12 GiB VRAM empfohlen (getestet: 24 GiB); ohne GPU nur kleine Modelle |
| Platte | ≥ 30 GB frei für Images und Modelle |
| Software | Docker 25+ mit Compose v2, Python 3.12+, Node 22+, nftables, Ollama |

## Ports (nur 127.0.0.1)
API/Oberfläche 8900, Frontend-Dev 8901, Prometheus 8902, Postgres 55432, Redis 56379.

## Datenbanken & Werkzeuge
PostgreSQL und Redis laufen als eigene Container (nur localhost). Sicherheitswerkzeuge (nmap, tshark, …)
laufen ausschließlich **in Containern**, nicht auf dem Host.

## Durchgeführter Isolationstest (kritischer Befund)
Test: `docker network create --internal`, Alpine-Container mit `--cap-drop ALL --read-only --no-new-privileges`.

| Ziel | Ergebnis |
|---|---|
| Internet (1.1.1.1) | blockiert ✔ |
| Host-Ollama über das Bridge-Gateway (:11434) | **erreichbar ✘** |

**Konsequenz:** „internal“-Docker-Netze allein isolieren nicht vom Host. Jeder Simulations-Container könnte
Ollama (und andere auf 0.0.0.0 lauschende Dienste) ansprechen. Eine Host-Firewall-Regel (nftables, Eingang von
Lab-Bridges → Host verwerfen) ist **Pflicht**, sonst startet keine Simulation (`scripts/firewall/install.sh`).
