# Phase 6 – Red vs Blue & Performance-Auswertung (abgeschlossen 2026-11-21)

## Leitgedanke
Jetzt handeln die Agenten autonom – aber die Sicherheitsarchitektur bleibt unangetastet: Das Modell
**schlägt** einen Schritt vor (AGENT_CLAIM, zählt nichts), die deterministische White-Team-Policy
**entscheidet**, und nur das echte Werkzeugergebnis (TOOL_RESULT) ist ein Fakt. Die Schleife ist streng
begrenzt und bricht bei Not-Aus/Scheduler-Stopp sofort ab.

## Bausteine
| Teil | Datei | Aufgabe |
|---|---|---|
| Orchestrierung | `simulation/orchestrator.py` | Zustand→Prompt, Modellaufruf, JSON-Vorschlag parsen, Ausführung über Policy, Rundenlauf |
| Auswertung | `analytics/performance.py` | Metriken je Simulation/Agent aus Ereignissen; Punkte nur aus Fakten |
| Modellanbindung | `api.py` → `Lab._model_fn` | Agenten-Modellaufruf immer über den Scheduler (GPU-Queue, Not-Aus-fähig) |

## Ablauf eines autonomen Laufs
1. Pro Agent wird ein kompakter Zustand gebaut: Rolle, Ziele (nur Namen), eigene Lernziele, verfügbare
   Werkzeuge mit Parameter-Hinweisen, bisherige Fakten.
2. Das Modell antwortet mit **einem** JSON-Schritt: `{"tool": …, "params": {…}}` oder `{"done": true}`.
3. Der Vorschlag wird als AGENT_CLAIM protokolliert (Behauptung, keine Wertung).
4. `done`/ungültig → Agent pausiert; sonst führt die Engine den Schritt Policy-geprüft aus (Phase 4).
5. Nach jeder Runde Bewertung; Ende, wenn alle Lernziele erfüllt sind oder ein Limit greift
   (`max_rounds`, `max_steps`, Zeit, Not-Aus).

Grenzen: Runden- und Schrittlimit, Werkzeug-Budget je Agent, Modell-Zeitlimit; ein Agentenfehler kippt
den Lauf nicht; `stop_check` (Not-Aus/Halt) bricht sofort ab.

## Auswertung
- **Pro Agent**: Vorschläge, Freigaben/Ablehnungen der Policy, Werkzeug-Läufe, gefundene offene Ports,
  Modellaufrufe/Tokens/Ø-Dauer.
- **Pro Simulation**: Punktestand Red/Blue, erfüllte Lernziele, Sieger (höherer Anteil erreichter eigener
  Lernziele), Zusammenfassung des autonomen Laufs.
- **Übersicht**: Zahl der Simulationen je Zustand, Siege Red/Blue, Gesamtpunkte.

## API (neu)
`POST /api/simulations/{id}/autorun` (Hintergrund) · `GET /api/simulations/{id}/autorun` (Status) ·
`GET /api/analytics/overview` · `GET /api/analytics/simulations/{id}`

## Oberfläche
- **Live Simulation**: Knopf „▶ Autonom ausführen" (zeigt „läuft …", Punkte aktualisieren sich live).
- **Red/Blue Team**: Vorschläge (Behauptungen) getrennt von Fakten (echte Werkzeugergebnisse).
- **Performance Analytics**: Übersicht + Auswertung je Simulation (Agententabelle, Lernzieltafel, Sieger).

## Echter End-to-End-Lauf (Beleg)
Zwei `qwen3:8b`-Agenten im Szenario `recon-basics`: Red wählte autonom Host-Erkennung → Port-Scan →
HTTP-Abruf (alle 3 Red-Lernziele, 25 Punkte), Blue die Port-Bestandsaufnahme (10 Punkte). **Alle 4
Lernziele erfüllt, 0 Policy-Ablehnungen**, echte nmap/curl-Läufe in der isolierten Zone C.

### Dabei gefundener Prompt-Schwachpunkt (behoben)
Im ersten Lauf übernahm das Modell den Typ-Hinweis `"str?"` wörtlich als Parameterwert → die Policy wies
Blue jedes Mal korrekt ab (fail-safe, kein Bug). Der Prompt nennt Parameter jetzt klar mit Typ, Pflicht,
Hinweis/Beispiel und Standardwert und verbietet Typnamen als Werte. Danach kam Blue sauber durch.

## Tests
181 grün (Unit + Integration). Neu: `test_orchestrator_unit.py` (Parser, autonomer Lauf erreicht alle
Lernziele, Begrenzung bei Modell-Geschwätz, sofortiger Abbruch per stop_check), `test_performance_unit.py`
(Zählungen, Sieger, Übersicht), API-Tests (autorun-Hintergrundlauf, Auswertung). Zusätzlich ein echter
Lauf mit `qwen3:8b` gegen die laufende Control Plane.
