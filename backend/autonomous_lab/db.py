from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


# Postgres: Ereignistabelle ist append-only. UPDATE/DELETE/TRUNCATE werden verweigert.
# Wer den Trigger als Admin entfernt und Daten ändert, wird von der Hashkette erkannt.
_PG_APPEND_ONLY = [
    """
    CREATE OR REPLACE FUNCTION al_events_append_only() RETURNS trigger AS $$
    BEGIN
      RAISE EXCEPTION 'events table is append-only (% blocked)', TG_OP;
    END; $$ LANGUAGE plpgsql;
    """,
    "DROP TRIGGER IF EXISTS al_events_no_update ON events;",
    """CREATE TRIGGER al_events_no_update BEFORE UPDATE OR DELETE ON events
       FOR EACH ROW EXECUTE FUNCTION al_events_append_only();""",
    "DROP TRIGGER IF EXISTS al_events_no_truncate ON events;",
    """CREATE TRIGGER al_events_no_truncate BEFORE TRUNCATE ON events
       FOR EACH STATEMENT EXECUTE FUNCTION al_events_append_only();""",
]

_SQLITE_APPEND_ONLY = [
    """CREATE TRIGGER IF NOT EXISTS al_events_no_update BEFORE UPDATE ON events
       BEGIN SELECT RAISE(ABORT, 'events table is append-only (UPDATE blocked)'); END;""",
    """CREATE TRIGGER IF NOT EXISTS al_events_no_delete BEFORE DELETE ON events
       BEGIN SELECT RAISE(ABORT, 'events table is append-only (DELETE blocked)'); END;""",
]


def make_engine(url: str) -> Engine:
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
    return engine


def init_db(engine: Engine) -> None:
    from . import models  # noqa: F401  (Tabellen registrieren)

    Base.metadata.create_all(engine)
    stmts = _SQLITE_APPEND_ONLY if engine.dialect.name == "sqlite" else _PG_APPEND_ONLY
    with engine.begin() as conn:
        for s in stmts:
            conn.execute(text(s))
        # Kettenkopf-Zeile für serialisierte Anhänge
        conn.execute(text(
            "INSERT INTO event_chain_head (id, last_seq, last_hash) "
            "SELECT 1, 0, :g WHERE NOT EXISTS (SELECT 1 FROM event_chain_head WHERE id = 1)"
        ), {"g": "0" * 64})


def make_sessionmaker(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False)
