# Verbesserungen 1–4 (2026-11-21)

Nach Abschluss von Phase 1–6 auf Userwunsch umgesetzt – Komfort und Ehrlichkeit, keine Änderung der
harten Sicherheitsgarantien.

## 1 – Optionales API-Token + Loopback-Schutz
- Neue Einstellung `AL_API_TOKEN` (Standard leer = unverändert, nur auf Loopback sinnvoll).
- Ist ein Token gesetzt, verlangt **jede** `/api`-Anfrage außer `/api/health` einen
  `Authorization: Bearer <token>` (konstantzeitiger Vergleich). `/api/health` bleibt frei, damit die
  Start-Bereitschaftsprüfung weiter funktioniert.
- **Startschutz:** Ohne Token darf die API nicht an eine Nicht-Loopback-Adresse gebunden werden – die
  Control Plane verweigert sonst den Start (keine versehentlich offene, ungeschützte API).
- Die (gleichherkünftige) Oberfläche bekommt das Token bei gesetztem Token automatisch über
  `window.__AL_TOKEN__` eingespielt und sendet es mit – ohne manuelle Eingabe.

## 2 – `defense.traffic_capture` ehrlich gekennzeichnet
- Ein Live-Mitschnitt mit tshark braucht `CAP_NET_RAW`; die Container-Härtung entzieht aber **alle**
  Capabilities. Das Werkzeug konnte im Agenten-Container nie funktionieren.
- Es ist jetzt – wie Burp Community – klar als **nicht automatisierbar** geführt (mit Begründung), statt
  scheinbar verfügbar zu sein. Das Szenario `two-services` nutzt stattdessen eine erreichbare
  Port-Bestandsaufnahme beider Dienste.
- **Ausblick (sauberer Weg):** ein eigener Blue-Sensor-Container mit `NET_RAW` am Sim-Netz
  (Architektur-Doku: „Blue-Sensoren am Sim-Netz"). Der Objective-Typ `blue_capture` bleibt dafür
  reserviert und dokumentiert.

## 3 – Live-Verlauf während des autonomen Laufs
- In der Simulations-Detailansicht zeigt ein **Live-Verlauf** die letzten Schritte in Echtzeit:
  Vorschlag des Agenten (Behauptung) → Policy-Entscheidung → echtes Ergebnis. Während „Autonom ausführen"
  läuft, aktualisiert er sich schnell und zeigt den Laufstatus an.

## 4 – Eigene Szenarien in der Oberfläche
- Neuer Endpunkt `POST /api/scenarios/validate` prüft ein Szenario, ohne es zu starten.
- „+ Neue Simulation" hat jetzt den Modus **„Eigenes Szenario"**: ein JSON-Editor (vorbefüllte Vorlage)
  mit „Prüfen"-Knopf (sofortige Rückmeldung) und direktem Start über `custom`.

## Tests
157 Unit-Tests grün (inkl. Token-Pflicht/Loopback-Schutz, Katalog-Ehrlichkeit, Szenario-Validierung,
Start aus eigenem Szenario), Browser-Smoke aller 15 Ansichten grün.
