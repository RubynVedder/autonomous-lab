# Phase 5 – Simulations-Engine & Szenario-Baukasten (abgeschlossen 2026-11-21)

## Leitgedanke
Ein Szenario wird zu einer laufenden, vollständig isolierten Umgebung aufgebaut (Netz + Ziele + Agenten).
Die Engine hält den Zustand dauerhaft in der DB und **bewertet Lernziele nur aus echten Fakten**
(TOOL_RESULT), nie aus Behauptungen eines Agenten. Autonome Agenten-Schleifen folgen in Phase 6; hier
wird die Umgebung bereitgestellt und Werkzeugausführung Policy-geprüft ermöglicht.

## Bausteine
| Teil | Datei | Aufgabe |
|---|---|---|
| Szenario-Baukasten | `simulation/scenarios.py` | Vorlagen + eigene Szenarien (Ziele, Lernziele), streng geprüft |
| Simulations-Engine | `simulation/engine.py` | Lebenszyklus, Ziel-/Agenten-Auflösung, Objective-Bewertung, Punkte |
| Umgebungsaufbau | `sandbox/manager.py` → `start_simulation_env` | Preflight → Netz + Ziel-Container + Agenten-Container |
| Persistenz | `models.py` → `Simulation` | Zustand + Ergebnis überleben Neustarts |

## Lebenszyklus
`CREATED → PREFLIGHT → RUNNING → COMPLETED` (bzw. `FAILED`/`STOPPED`).
- **create**: Szenario wählen (Vorlage oder eigenes), Agenten zuordnen. Die Engine verlangt Agenten für
  **alle** von den Lernzielen geforderten Teams.
- **start**: Sicherheits-Preflight (fail-closed), dann Netz + Dienst-Ziele + Agenten-Container. Die
  Namen→IP-Karte der Ziele wird gespeichert – nur darüber dürfen Werkzeuge Ziele ansprechen.
- **tool**: Werkzeug über die Simulation ausführen → geht durch die White-Team-Policy (Phase 4).
- **evaluate**: Lernziele gegen die Fakten prüfen, Punktestand (Red/Blue) berechnen und speichern.
- **stop**: Abschlussbewertung, Teardown der Sandbox, Agenten auf COMPLETED.

## Szenarien (Vorlagen)
| ID | Ziele | Lernziele |
|---|---|---|
| `recon-basics` | web01 (HTTP:8080) | Red: Host erreichbar, Port 8080, HTTP-Antwort · Blue: Port-Bestandsaufnahme |
| `two-services` | web01, app02 | Red: Ports beider Dienste · Blue: Mitschnitt + Bestandsaufnahme |

Ziele sind echte Dienst-Container **oder** abstrakte Objekte (`ABSTRACT`, z. B. „Windows-Server"),
die ehrlich als solche gekennzeichnet werden. Eigene Szenarien lassen sich als Beschreibung übergeben
(`custom`) und werden genauso streng geprüft.

## Bewertung (nur aus Fakten)
Jedes Lernziel hat eine Art, die gegen TOOL_RESULT-Fakten geprüft wird – und **nur** gegen Fakten des
jeweils zuständigen Teams:
`red_host_up`, `red_open_port`, `red_http_detect`, `blue_port_inventory`, `blue_capture`.
Ein Red-Fakt kann kein Blue-Lernziel erfüllen und umgekehrt.

## API (neu)
`GET /api/scenarios` · `GET/POST /api/simulations` · `GET /api/simulations/{id}` ·
`POST /api/simulations/{id}/{start|tool|evaluate|stop}`

## Oberfläche
- **Live Simulation**: Simulationen anlegen (Szenario + Agenten), starten, Werkzeuge Policy-geprüft
  ausführen, Punktestand und Lernziel-Tafel live, stoppen.
- **Scenario Builder**: Vorlagen mit Zielen und Lernzielen.
- **Command Center**: „Aktive Simulationen" zeigt jetzt echte Zahlen.

## Wichtiger Fix während der Umsetzung
`ToolExecutor` und `SimulationEngine` hatten sich die Sandbox-Instanz im Konstruktor gemerkt, während die
Tests `L.sandbox` erst danach austauschten → Werkzeuge liefen versehentlich gegen die echte Sandbox. Die
Sandbox wird jetzt **vor** den abhängigen Diensten festgelegt (`Lab.__init__`), sodass alle dieselbe
Instanz nutzen. Nebeneffekt: die Unit-Tests laufen wieder ohne Docker (2–3 s statt 17 s).

## Tests
172 grün. Neu: `test_scenarios_unit.py`, `test_simulation_engine.py` (Lebenszyklus + Bewertung, Fake-
Sandbox), API-Tests, `test_integration_simulation.py` (echte Sandbox: recon-basics von Start bis Bewertung,
Red 25 / Blue 10 aus echten nmap/curl-Fakten, sauberes Teardown). Oberfläche: Typprüfung + Browser-Smoke
aller Ansichten grün.
