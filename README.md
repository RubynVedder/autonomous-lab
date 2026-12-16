# AUTONOMOUS LAB by Rubyn AI

🇬🇧 [English version](README.en.md)

[![AUTONOMOUS LAB – Video ansehen](https://img.youtube.com/vi/GXVtxluSuqI/hqdefault.jpg)](https://youtu.be/GXVtxluSuqI)

**Alle Funktionen in gut 2 Minuten:** Sandbox, Registries, Sicherheits-Preflight, echter autonomer Red-vs.-Blue-Lauf (Red 25/25, Blue 10/10), Event Timeline, Selbst-Audit – https://youtu.be/GXVtxluSuqI

Isolierte, lokale **Multi-Agenten-Cyber-Range** (Red / Blue / White Team). Sprachmodelle aus [Ollama](https://ollama.com) steuern Angreifer- und Verteidiger-Agenten, die in abgeschotteten Docker-Containern gegeneinander antreten – gegen **eigene, simulierte Laborziele**, nie gegen echte Netze.

**Leitprinzip: Die KI denkt, die Engine entscheidet.** Agenten schlagen nur Werkzeug + Parameter vor (JSON). Eine deterministische White-Team-Policy (kein LLM) prüft jeden Wunsch und führt ihn ausschließlich in der isolierten Simulationszone aus. Punkte gibt es nur für echte, von der Engine erzeugte Werkzeugergebnisse – nie für Behauptungen eines Modells.

## 📦 Download

**[Release v1.0.0](https://github.com/RubynVedder/autonomous-lab/releases/tag/v1.0.0)** – Quellcode als ZIP, Installation siehe unten.

## Funktionen

| Bereich | Inhalt |
|---|---|
| **Control Plane** | FastAPI (127.0.0.1:8900), einziger Nutzer des Docker-Sockets, React-Oberfläche mit 17 Seiten |
| **Sandbox** | Gehärtete Container (cap_drop ALL, read-only, no-new-privileges, Ressourcenlimits), optional **gVisor** und eigenes **AppArmor**-Profil |
| **Netzwerkzonen** | A: nur GitHub-Allowlist-Proxy · B: kein Netz (Scanner) · C: Simulation, intern, ohne Internet und ohne Host |
| **Host-Firewall** | nftables-Tabelle `inet autonomous_lab` – Pflicht, sonst startet keine Simulation; Not-Aus (`lockdown`) |
| **Werkzeug-Katalog** | registrierte Operationen mit Parameterschema (nmap, curl, tshark …), Rate-Limit je Agent |
| **Simulation** | Szenario-Baukasten (Vorlagen + eigene Szenarien als JSON), Lernziele nur aus Fakten |
| **Red vs. Blue** | autonome Runden mit Budget-/Zeitlimit, Blue-Sensor (Netzmitschnitt), Live-Scoreboard |
| **Auswertung** | Performance je Agent/Modell, Angriffskorrelation, revisionssicheres Event-Log (SHA-256-Hashkette) |
| **Security Test Suite** | Selbst-Audit (ATK-001…018, DEF-001…005) mit ehrlichen Verdikten PASS/PARTIAL/FAIL/N_A |

## Voraussetzungen

- Linux mit cgroup v2, AppArmor, nftables (getestet: Ubuntu 26.04)
- Docker 25+ mit Compose v2 (Benutzer in Gruppe `docker`)
- Python 3.12+, Node.js 22+
- Ollama mit mindestens einem Modell mit Tool-Calling, z. B. `ollama pull qwen3:8b`
- `sudo` für drei einmalige Root-Schritte (Firewall, optional gVisor/AppArmor)

## Installation

```bash
git clone https://github.com/RubynVedder/autonomous-lab.git
cd autonomous-lab
scripts/setup.sh                 # venv, zufälliges DB-Passwort, .env, Oberfläche (--desktop: Starter anlegen)
sudo ./scripts/firewall/install.sh   # PFLICHT: Host-Firewall + sudoers-Regel nur für dieses Werkzeug
sudo ./scripts/gvisor/install.sh     # optional: stärkere Kernel-Isolation
sudo ./scripts/apparmor/install.sh   # optional: eigenes AppArmor-Profil (mit Rauchtest + Selbst-Rückbau)
```

Lies die Root-Skripte vor dem Ausführen – sie sind kurz und kommentiert. Der Docker-Daemon wird **nicht** umkonfiguriert.

## Erster Testlauf

```bash
scripts/test.sh --unit     # Unit-Tests ohne externe Dienste
scripts/start.sh           # Postgres/Redis starten, Firewall prüfen, Control Plane → http://127.0.0.1:8900
```

In der Oberfläche:
1. **Preflight** – alle Prüfungen grün? (Firewall, Runtime, Images, Ollama)
2. **Model Registry** – Ollama-Modelle werden erkannt
3. **Team-Aufstellung** – je einen Red- und Blue-Agenten mit Modell anlegen
4. **Neue Simulation** – Vorlage `recon-basics` wählen, starten
5. **Live Simulation / Scoreboard** – Runden, Werkzeugergebnisse und erreichte Ziele verfolgen
6. **Security Test Suite** – Selbst-Audit laufen lassen

Die Agenten-Images werden beim ersten Bedarf lokal gebaut (`images/`). Komplette Tests inkl. Docker/Postgres/Ollama: `scripts/test.sh`.

```bash
scripts/stop.sh            # --all stoppt auch Postgres/Redis
scripts/backup.sh create   # Sicherung von DB + Event-Anker
```

## Konfiguration

Siehe `.env.example` (Präfix `AL_`). Wichtig: `AL_OLLAMA_URL`, `AL_API_TOKEN` (Pflicht, falls nicht nur auf Loopback), `AL_SCHEDULER_CONCURRENCY`, `AL_MAX_MODEL_BYTES`, `AL_CONTAINER_RUNTIME`, `AL_APPARMOR_PROFILE`.

## Eigene Szenarien

In der Oberfläche unter **Live Simulation → „+ Neue Simulation“ → „Eigenes Szenario“** (JSON); Prüfung vorab über `POST /api/scenarios/validate`. Vorlagen und Schema: `backend/autonomous_lab/simulation/scenarios.py`.

## Aufbau

```
backend/autonomous_lab/   Control Plane (api, sandbox/, tools/, simulation/, analytics/, security_suite …)
frontend/                 React/Vite-Oberfläche
images/                   Dockerfiles: agent-base, agent-tools, repo-proxy
security/apparmor/        AppArmor-Profil
scripts/                  setup, start/stop, test, backup, firewall/gvisor/apparmor-Installer
tests/                    pytest (Unit + Integration) – `scripts/test.sh --unit` in Sekunden; die volle Suite startet echte Container und braucht mehrere Minuten
docs/                     Architektur, Sicherheitskonzept, Entscheidungen, Phasen 1–8
```

## Sicherheitshinweis

Nur auf einem eigenen Rechner und gegen die mitgelieferten Simulationsziele verwenden. Die Isolation ist mehrschichtig, aber kein Ersatz für ein dediziertes Testsystem. Details: `docs/02-ARCHITEKTUR-UND-SICHERHEIT.md`, `docs/12-SECURITY-SUITE.md`.

## Lizenz

MIT, siehe [LICENSE](LICENSE).

---

Ideen, Konzeptionen und Umsetzungen in Zusammenarbeit mit Richel Vedder.
