import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from autonomous_lab.domain import EventType
from autonomous_lab.events import GENESIS


def _fill(events, n=5):
    return [events.append(EventType.SYSTEM_EVENT, f"test.{i}", payload={"i": i}) for i in range(n)]


def test_chain_links_and_verifies(events):
    evs = _fill(events)
    assert evs[0].prev_hash == GENESIS
    for a, b in zip(evs, evs[1:]):
        assert b.prev_hash == a.hash and b.seq == a.seq + 1
    rep = events.verify()
    assert rep.ok and rep.checked == 5 and rep.head_hash == evs[-1].hash


def test_empty_chain_ok(events):
    assert events.verify().ok


def test_update_and_delete_blocked(events, engine):
    _fill(events, 2)
    with pytest.raises(DatabaseError, match="append-only"):
        with engine.begin() as c:
            c.execute(text("UPDATE events SET action='x' WHERE seq=1"))
    with pytest.raises(DatabaseError, match="append-only"):
        with engine.begin() as c:
            c.execute(text("DELETE FROM events WHERE seq=2"))


def test_tampering_detected_even_if_trigger_removed(events, engine):
    """Ein Admin entfernt den Schutz-Trigger und ändert Daten → Hashkette meldet es."""
    _fill(events, 4)
    with engine.begin() as c:
        c.execute(text("DROP TRIGGER al_events_no_update"))
        c.execute(text("UPDATE events SET payload='{\"i\": 99}' WHERE seq=2"))
    rep = events.verify()
    assert not rep.ok and rep.first_bad_seq == 2 and "Inhalt" in rep.reason


def test_recomputed_hash_breaks_next_link(events, engine):
    """Auch wer den Hash einer Zeile neu berechnet, bricht die Verkettung zur nächsten."""
    from autonomous_lab.events import HASHED_FIELDS, compute_hash
    from autonomous_lab.models import Event
    evs = _fill(events, 3)
    with engine.begin() as c:
        c.execute(text("DROP TRIGGER al_events_no_update"))
    f = {k: getattr(evs[1], k) for k in HASHED_FIELDS}
    f["action"] = "gefälscht"
    new_hash = compute_hash(f)
    with engine.begin() as c:
        c.execute(text("UPDATE events SET action='gefälscht', hash=:h WHERE seq=2"), {"h": new_hash})
    rep = events.verify()
    assert not rep.ok and rep.first_bad_seq == 3 and "prev_hash" in rep.reason
    assert Event  # noqa


def test_truncated_tail_detected(events, engine):
    _fill(events, 3)
    with engine.begin() as c:
        c.execute(text("DROP TRIGGER al_events_no_delete"))
        c.execute(text("DELETE FROM events WHERE seq=3"))
    rep = events.verify()
    assert not rep.ok and "Kettenkopf" in rep.reason


def test_concurrent_appends_keep_chain(events):
    def worker(k):
        for i in range(20):
            events.append(EventType.SYSTEM_EVENT, f"t{k}.{i}")
    ts = [threading.Thread(target=worker, args=(k,)) for k in range(5)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    rep = events.verify()
    assert rep.ok and rep.checked == 100


def test_list_filters(events):
    events.append(EventType.AGENT_CLAIM, "a", agent_id="A1", simulation_id="S1")
    events.append(EventType.TOOL_RESULT, "b", agent_id="A2", simulation_id="S1")
    events.append(EventType.TOOL_RESULT, "c", agent_id="A1", simulation_id="S2")
    assert [e.action for e in events.list(agent_id="A1")] == ["a", "c"]
    assert [e.action for e in events.list(simulation_id="S1", type="TOOL_RESULT")] == ["b"]
    assert [e.action for e in events.list(after_seq=2)] == ["c"]
