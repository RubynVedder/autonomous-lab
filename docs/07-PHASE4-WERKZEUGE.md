# Phase 4 – Werkzeuge & Repository-Manager (abgeschlossen 2026-11-21)

## Leitgedanke
„KI denkt, Engine entscheidet." Ein Agent wählt nie ein Kommando, sondern nur **Werkzeug-ID + Parameter**.
Die Control Plane prüft den Wunsch deterministisch (White-Team-Policy), baut daraus die Kommandozeile und
führt sie ausschließlich in Zone C gegen Simulationsziele aus. Freie Kommandos sind technisch unmöglich.

## Bausteine
| Teil | Datei | Aufgabe |
|---|---|---|
| Werkzeug-Katalog | `tools/registry.py` | registrierte Operationen mit festem Parameterschema, Team-Bereich, Zone, Zeitlimit |
| White-Team-Policy | `tools/policy.py` | deterministische Freigabe: Team, Freigabe im Profil, Budget, Parameter, Ziel-im-Sim-Set |
| Tool Execution Manager | `tools/executor.py` | einziger Ausführungsweg: Policy → `exec` in Sandbox → Fakten → Audit |
| Fakten-Auswertung | `tools/findings.py` | liest offene Ports, HTTP-Status usw. aus echter Ausgabe (Grundlage für Bewertung) |
| Ausführung | `sandbox/manager.py` → `exec_tool` | Kommando im laufenden Agenten-Container, Zeitlimit via `timeout` im Container |
| Werkzeug-Image | `images/agent-tools/` | schlank: Alpine + nmap/curl/tshark/tcpdump (kein Kali-Multi-GB) |
| Repository-Manager | `repository.py` | auditierte Pipeline mit GitHub-Allowlist |

## Werkzeug-Katalog (Stand Phase 4)
| ID | Teams | Programm | Zweck |
|---|---|---|---|
| `recon.host_discovery` | RED, BLUE | nmap | TCP-Ping: lebt das Ziel? |
| `recon.port_scan` | RED, BLUE | nmap `-sT` | offene Ports (Connect-Scan, kein Rohsocket) |
| `recon.banner` | RED, BLUE | nmap | Dienst-Banner eines Ports |
| `recon.http_head` | RED, BLUE | curl | HTTP-Kopf + Anfang (max. 1 MB) |
| `defense.port_inventory` | BLUE | nmap | Soll/Ist-Abgleich offener Ports eigener Dienste |
| `defense.traffic_capture` | BLUE | tshark | kurzer Mitschnitt, Gegenstellen-Zusammenfassung |
| `burpsuite.community` | – | – | **nicht automatisierbar** (keine API) – ehrlich so gekennzeichnet |

## Sicherheitszusagen der Policy
1. Nur Werkzeuge, die im Agentenprofil freigegeben sind (`tool_permissions`).
2. Team-Bereich: Red darf keine `defense.*`-Werkzeuge, Blue keine reinen Red-Werkzeuge.
3. **Ziele nur aus der laufenden Simulation.** Ein Ziel ist ein Sim-Name (`web01`), nie eine IP/Host/Internet.
   Die Engine löst den Namen zur simulationsinternen IP auf; alles andere wird abgelehnt.
4. Parameter werden streng geprüft (Portbereiche 1–65535, Pfade ohne `..`, Enums, Grenzen).
5. Aufruf-Budget pro Agent (`max_tool_calls`) wird über die Ereigniszahl erzwungen.
6. Zeitlimit je Werkzeug, erzwungen durch `timeout` **im** Container.
7. Jeder Wunsch erzeugt POLICY_DECISION (ALLOWED/DENIED), jede Ausführung TOOL_EXECUTION + TOOL_RESULT.
   Punkte/Fortschritt entstehen nur aus den Fakten in TOOL_RESULT, nie aus Agenten-Behauptungen.

## Repository-Manager
- Quelle muss auf der GitHub-Allowlist liegen (E5): github.com, codeload/objects/api.github.com.
- Pipeline `DISCOVERED → FETCHED → SCANNED → APPROVED/REJECTED → INSTALLED`, jede als auditierte Aktion.
- **Es wird kein Fremdcode ausgeführt.** „Installieren" vermerkt nur die Freigabe; ein Image entsteht
  weiterhin nur über ein eigenes, geprüftes Dockerfile (E6).

## API (neu)
`GET /api/tools[?team=]` · `POST /api/tools/preview` (Policy-Trockenlauf) ·
`GET/POST /api/repos` · `GET /api/repos/{id}` · `POST /api/repos/{id}/{fetch|approve|reject|install}` ·
`POST /api/repos/{id}/scan`

## Oberfläche
- **Kali Tool Registry**: Katalog + „Policy-Trockenlauf" (zeigt Freigabe/Ablehnung und die gebaute
  Kommandozeile, ohne etwas auszuführen).
- **Repository Manager**: URL erfassen, Pipeline-Schritte als Knöpfe, Status je Kandidat.
- **Agent anlegen**: Werkzeugrechte werden jetzt hier vergeben (team-gefiltert).

## Tests
153 grün (Unit + Integration runc & gVisor). Neu: `test_tools_unit.py`, `test_tool_executor.py`,
`test_repository_unit.py`, API-Tests, `test_integration_tools.py` (echter nmap-Scan gegen ein Sim-Ziel
findet den offenen Port; unbekannte Ziele werden abgelehnt). Oberfläche: Typprüfung + Browser-Smoke aller
Ansichten grün.
