"""Integration gegen echte Dienste: Postgres-Container und lokales Ollama.

Start: .venv/bin/pytest -m integration
"""
import os
import threading
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from autonomous_lab.config import Settings
from autonomous_lab.db import init_db, make_engine, make_sessionmaker
from autonomous_lab.domain import EventType
from autonomous_lab.events import EventStore
from autonomous_lab.ollama import OllamaClient
from autonomous_lab.scheduler import ModelScheduler

pytestmark = pytest.mark.integration
CHAT_MODEL = os.environ.get("AL_TEST_MODEL", "qwen2.5:latest")


@pytest.fixture
def pg():
    """Eigene, wegwerfbare Datenbank pro Test – die echte Lab-DB bleibt unberührt."""
    base = Settings().db_url()
    admin = make_engine(base.rsplit("/", 1)[0] + "/postgres").execution_options(isolation_level="AUTOCOMMIT")
    name = f"al_test_{uuid.uuid4().hex[:8]}"
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Postgres nicht erreichbar: {e}")
    eng = make_engine(base.rsplit("/", 1)[0] + "/" + name)
    init_db(eng)
    yield eng
    eng.dispose()
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin.dispose()


def test_pg_append_only_and_chain(pg):
    ev = EventStore(make_sessionmaker(pg))
    for i in range(3):
        ev.append(EventType.SYSTEM_EVENT, f"pg.{i}", payload={"i": i})
    assert ev.verify().ok
    for stmt in ("UPDATE events SET action='x'", "DELETE FROM events", "TRUNCATE events"):
        with pytest.raises(DatabaseError, match="append-only"):
            with pg.begin() as c:
                c.execute(text(stmt))
    init_db(pg)  # idempotent
    assert ev.verify().ok


def test_pg_tamper_detection(pg):
    ev = EventStore(make_sessionmaker(pg))
    for i in range(3):
        ev.append(EventType.SYSTEM_EVENT, f"pg.{i}")
    with pg.begin() as c:
        c.execute(text("ALTER TABLE events DISABLE TRIGGER al_events_no_update"))
        c.execute(text("UPDATE events SET status='FAKE' WHERE seq=2"))
    rep = ev.verify()
    assert not rep.ok and rep.first_bad_seq == 2


def test_pg_concurrent_appends_from_two_stores(pg):
    """Zwei getrennte Store-Instanzen (wie zwei Prozesse) → DB-Sperre hält die Kette lückenlos."""
    a, b = EventStore(make_sessionmaker(pg)), EventStore(make_sessionmaker(pg))

    def run(store, tag):
        for i in range(25):
            store.append(EventType.SYSTEM_EVENT, f"{tag}.{i}")
    ts = [threading.Thread(target=run, args=(s, t)) for s, t in ((a, "a"), (b, "b"), (a, "c"), (b, "d"))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    rep = a.verify()
    assert rep.ok and rep.checked == 100


async def test_real_ollama_detected():
    c = OllamaClient(Settings().ollama_url)
    try:
        ver = await c.version()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Ollama nicht erreichbar: {e}")
    models = await c.list_models()
    assert ver and models and all(m.size_bytes > 0 for m in models)


async def test_real_ollama_chat_through_scheduler(pg):
    c = OllamaClient(Settings().ollama_url)
    names = [m.name for m in await c.list_models()]
    if CHAT_MODEL not in names:
        pytest.skip(f"{CHAT_MODEL} nicht installiert")
    sm = make_sessionmaker(pg)
    ev = EventStore(sm)
    s = ModelScheduler(c, ev, sm, max_model_bytes=Settings().max_model_bytes)
    s.start()
    try:
        r = await s.submit(CHAT_MODEL, [{"role": "user", "content": "Antworte nur mit dem Wort: OK"}],
                           options={"num_predict": 10, "temperature": 0}, timeout=180)
    finally:
        await s.stop()
    assert "OK" in r.content.upper() and r.completion_tokens
    call = ev.list(type="MODEL_CALL")[0]
    assert call.status == "OK" and call.resources["completion_tokens"] == r.completion_tokens
