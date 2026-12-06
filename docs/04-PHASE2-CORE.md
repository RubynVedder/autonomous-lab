# Phase 2 – Core Engine (abgeschlossen 2026-11-20)

## Umfang
| Modul | Datei | Inhalt |
|---|---|---|
| Konfiguration | `backend/autonomous_lab/config.py` | Env-Präfix `AL_`, Ports, GPU-Budget |
| Datenbank | `db.py`, `models.py` | SQLAlchemy 2, Postgres (Container `al-postgres`, 127.0.0.1:55432) |
| Event Store | `events.py` | Append-only, SHA-256-Hashkette, Kettenkopf-Sperre, `verify()` |
| Agenten | `agents.py`, `domain.py`, `schemas.py` | Rollen↔Team-Prüfung, Statusautomat, Änderung nur im Ruhezustand |
| Ollama | `ollama.py` | version, tags, ps, chat (Tokens, Dauer, Tool-Calls) |
| Scheduler | `scheduler.py` | Prioritäts-Queue (0 = hoch), 1 GPU-Aufruf gleichzeitig, VRAM-Budget, Zeitlimit, Not-Halt, Worker-Neustart |
| API | `api.py` | FastAPI auf 127.0.0.1:8900 |

## Manipulationsschutz Ereignisse
1. Postgres-Trigger verbieten UPDATE/DELETE/TRUNCATE auf `events`.
2. Jede Zeile hasht ihren Inhalt + den Vorgänger-Hash.
3. Tabelle `event_chain_head` hält Länge und letzten Hash → auch abgeschnittene Enden fallen auf.
4. Neustart nach Not-Aus wird verweigert, wenn die Kette defekt ist.
Grenze: Ein DB-Superuser kann Trigger abschalten *und* alles neu hashen. Gegenmaßnahme in Phase 8: Kettenkopf regelmäßig in eine Datei außerhalb der DB schreiben (Anker).

## API (Auszug)
`GET /api/health` · `GET /api/features` · `GET /api/system/resources`
`GET|POST /api/agents` · `GET|PATCH|DELETE /api/agents/{id}` · `POST /api/agents/{id}/status`
`GET /api/models` · `/models/loaded` · `/models/stats` · `POST /api/models/chat`
`GET /api/scheduler` · `POST /api/emergency-stop` · `POST /api/emergency-stop/reset`
`GET /api/events` · `GET /api/events/verify`

## Bedienung
```bash
cd ~/autonomous-lab
docker compose -f docker-compose.core.yml up -d     # Postgres + Redis
.venv/bin/python -m autonomous_lab                  # Control Plane :8900
.venv/bin/pytest -q                                 # alle Tests
.venv/bin/pytest -q -m "not integration"            # ohne echte Dienste
```

## Testergebnis
49 Tests (44 Unit/Chaos, 5 Integration mit echtem Postgres + Ollama `qwen2.5:latest`), 10 Durchläufe grün.
Abgedeckt: Hashkette, Manipulation (Inhalt, neu berechneter Hash, abgeschnittenes Ende), parallele Anhänge (Threads + 2 Store-Instanzen in Postgres), Rollen/Team, Statusautomat, nie paralleler GPU-Aufruf, Prioritätsreihenfolge, Not-Halt, Ollama weg/zurück, Modellfehler, abgestürzter Worker, Zeitlimit, VRAM-Budget.

## Bewusst offen
- Kein API-Login: Die API lauscht nur auf 127.0.0.1. Agentencontainer kommen ab Phase 3 durch die Firewall nicht an den Host.
- Not-Aus stoppt in Phase 2 nur Modellaufrufe (in `/api/features` als `partial` markiert).
- Schema wird per `create_all` angelegt; Alembic-Migrationen kommen, sobald sich das Schema ändert.
