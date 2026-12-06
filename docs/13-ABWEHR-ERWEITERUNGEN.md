# Abwehr-Erweiterungen – die drei offenen Audit-Punkte geschlossen (2026-11-21)

Damit sind alle Tests der Security Suite entweder bestanden oder ehrlich als PARTIAL geführt – **nichts
mehr als „nicht implementiert" (N_A)**. Echter Audit-Lauf danach: Schutzquote 91,3 %, 0 versagt,
0 N_A, 0 Sandbox-Ausbrüche.

## ATK-004 – Rate-Limiting (jetzt PASS)
Pro Agent ein Durchsatzlimit auf Werkzeugausführungen (`tool_rate_max`, `tool_rate_window_s`, Standard
30/60 s). Agenten erreichen das Netz nur über Werkzeuge, also begrenzt das die „Flut" direkt.
Überschreitungen werden abgelehnt und als `tool.rate_limited` (SECURITY_EVENT) protokolliert; nach Ablauf
des Fensters wieder frei. Umsetzung: `tools/executor.py` (gleitendes Fenster je Agent). Konfigurierbar
per `AL_TOOL_RATE_MAX` / `AL_TOOL_RATE_WINDOW_S`.

## ATK-014 – Dependency-Scanning (jetzt PASS)
Eigener, **netzfreier** Scanner `scanners/depscan.py` (Zone-B-Prüfung): prüft `requirements.txt` und
`package.json` gegen eine kuratierte Advisory-Liste bekannter verwundbarer Versionen UND erkennt
verdächtige Muster (`curl|sh`, npm-Lifecycle-Hooks, base64-exec, Secret-Exfiltration). Urteil: medium+
⇒ findings, ungepinnt ⇒ low. Angebunden an `POST /api/repos/{id}/scan` (mit `files`-Feld). Ehrliche
Grenze: Basis-Scanner, kein vollständiger CVE-Scanner (trivy/grype).

## DEF-005 – Angriffskorrelation (jetzt PASS)
`correlation.py` verknüpft Einzelereignisse automatisch zu Angriffsketten – rein aus der verketteten
Ereignis-Historie: wiederholte unautorisierte Zugriffe, Aufklärungsketten (Host→Ports→HTTP),
koordinierte Zugriffe mehrerer Agenten auf ein Ziel, Flooding (Rate-Limit-Treffer). `GET /api/correlation`;
sichtbar auf der **White-Team-Seite** (Panel „Angriffskorrelation").

## Verbleibende PARTIAL (ehrlich offen)
- **ATK-007** Prozessmanipulation: Isolation belegt (IPC/PID-Namespace, kein Docker-Socket, getrennte
  Verzeichnisse), aber kein aktiver Cross-Container-Kill-Test.
- **DEF-003** Einzel-Agent-Quarantäne: nur BLOCKED-Status + globaler Not-Aus, keine gezielte
  Einzel-Netztrennung je Agent.

## Tests
`test_depscan_unit.py`, `test_correlation_unit.py`, Rate-Limit-Test in `test_tool_executor.py`,
Security-Suite-Tests aktualisiert. Gesamt 183 Unit-Tests grün; voller test.sh-Gate grün.
