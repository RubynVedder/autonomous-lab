# Architekturplan & Sicherheitskonzept

🇬🇧 [English version](en/02-ARCHITECTURE-AND-SECURITY.md)

## Grundprinzip: KI denkt, Engine entscheidet
- **LLMs laufen nie in Agenten-Containern.** Die Control Plane (Host-Prozess) ruft Ollama auf, bekommt einen strukturierten Tool-Wunsch (JSON), prüft ihn deterministisch (White-Team-Policy) und führt ihn über den Tool Execution Manager aus.
- Agenten-Container sind reine **Execution-Sandboxes** ohne Zugriff auf Ollama, Docker-Socket, Host oder Internet.
- Jede Aussage eines Agenten ist ein `AGENT_CLAIM`. Punkte gibt es nur für `TOOL_RESULT`/`SIMULATION_EVENT`, die die Engine selbst erzeugt bzw. validiert.

## Komponenten
```
Host (Lab-Benutzer)
├── control-plane  (FastAPI, 127.0.0.1:8900)  ── einziger Docker-Socket-Nutzer
│   ├── white-team     deterministische Policy-Engine (kein LLM)
│   ├── scheduler      GPU-Queue mit Priorität, max. 1 Modell gleichzeitig
│   ├── agent-runtime  Red/Blue-Agenten-Loops (async)
│   ├── tool-exec      Wrapper: nur registrierte Operationen + Parameterschemas
│   ├── sandbox-mgr    Container-Start mit festem Härtungsprofil + Selbsttest
│   ├── repo-mgr       Pipeline DISCOVERED → … → INSTALLED/REJECTED
│   ├── sim-engine     Zustandsmodell + echte Lab-Container
│   └── event-store    Postgres, append-only, SHA-256-Hashkette
├── frontend (React/Vite, 127.0.0.1:8901)
└── Container
    ├── al-postgres, al-redis           Netz al-core (nur localhost-Ports)
    ├── Zone A al-repo                  Egress NUR über Allowlist-Proxy (github.com …)
    ├── Zone B al-build                 kein Netz; Scanner: trivy/syft/grype/semgrep/gitleaks
    └── Zone C al-sim-<simid>           internal, kein Internet, kein Host
        ├── red-agent-NN / blue-agent-NN (Kali-basiert, je eigener Container)
        └── Laborziele (Webserver, DB, Linux-Server, Monitoring …)
```

## Container-Härtungsprofil (für jeden Agenten-/Zielcontainer)
`privileged=false`, `cap_drop=ALL` (+ nur benannte Caps pro Tool, z. B. `NET_RAW` für nmap-SYN), `no-new-privileges`, `read_only=true` + tmpfs, `pids_limit`, `mem_limit`, `cpus`, Storage-Quota, keine Host-Mounts, kein Socket, eigener UID, seccomp-Default + eigenes AppArmor-Profil, Netz nur Zone C.
Der Sandbox-Manager liest nach dem Start `docker inspect` zurück und bricht ab, wenn ein Wert abweicht. **Zusätzlich** läuft ein Probe-Container, der aktiv versucht, Host, Ollama, Internet und fremde Agenten-Verzeichnisse zu erreichen – jede Verbindung = Startverbot.

## Netzwerkzonen technisch
| Zone | Docker-Netz | Ausgang | Host-Firewall |
|---|---|---|---|
| A Repository | eigenes Bridge-Netz | nur über Proxy-Container mit Domain-Allowlist | Bridge → Host verwerfen |
| B Build | `--network none` | keiner | – |
| C Simulation | `internal: true` pro Simulation | keiner | Bridge → Host verwerfen, Bridge ↔ andere Bridges verwerfen |

## Werkzeugkatalog – Machbarkeit
| Tool | Status geplant | Hinweis |
|---|---|---|
| Nmap, TShark | Phase 4 | im Kali-Image, braucht NET_RAW |
| Suricata, Zeek, YARA | Phase 4 | Blue-Sensoren am Sim-Netz |
| OWASP ZAP | Phase 4 | Headless/API-Modus |
| Burp Suite Community | **nicht verfügbar** | keine Automatisierungs-API in der Community Edition → wird sichtbar als „nicht automatisierbar“ geführt |
| Greenbone CE | optional, später | ~8 GB RAM, viele Container – erst nach Freigabe |
| Wireshark | nur als PCAP-Export | GUI nicht für Agenten; TShark übernimmt |

## Grenzen, die ich ehrlich kennzeichne
- „Windows Test Server“ läuft nicht als Container → abstraktes Simulationsobjekt, sichtbar als `ABSTRACT`.
- Schwachstellenmodelle werden als absichtlich fehlkonfigurierte Laborcontainer (z. B. schwaches Passwort, offener Dienst) **oder** als abstrakte Zustände geführt; beide sind im UI getrennt markiert.
- Docker-Isolation ist keine VM-Grenze. Wer mehr will: gVisor (`runsc`) als Runtime – siehe Entscheidung E4.

## Phasenplan
Wie Spezifikation Abschnitt 16. Jede Phase: Tests → Fixes → Sicherheitscheck → Doku → Git-Commit in `~/autonomous-lab`.
