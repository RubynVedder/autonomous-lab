"""Audit & Evidence Engine: append-only Ereignisse mit SHA-256-Hashkette."""
import hashlib
import json
import threading
import uuid
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from .domain import EventType
from .models import Event, EventChainHead

GENESIS = "0" * 64
HASHED_FIELDS = (
    "seq", "id", "ts", "type", "simulation_id", "agent_id", "team", "action", "tool_id",
    "parameters", "status", "result_ref", "duration_ms", "resources", "payload", "prev_hash",
)


def _norm_ts(ts: datetime) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def compute_hash(fields: dict[str, Any]) -> str:
    data = {k: fields.get(k) for k in HASHED_FIELDS}
    data["ts"] = _norm_ts(data["ts"])
    blob = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


@dataclass
class ChainReport:
    ok: bool
    checked: int
    head_hash: str
    first_bad_seq: int | None = None
    reason: str | None = None


class EventStore:
    def __init__(self, sm: sessionmaker):
        self._sm = sm
        self._lock = threading.Lock()  # zusätzlich zur DB-Sperre (SQLite in Tests)

    def append(
        self,
        type: EventType,
        action: str,
        *,
        simulation_id: str | None = None,
        agent_id: str | None = None,
        team: str | None = None,
        tool_id: str | None = None,
        parameters: dict | None = None,
        status: str = "OK",
        result_ref: str | None = None,
        duration_ms: float | None = None,
        resources: dict | None = None,
        payload: dict | None = None,
    ) -> Event:
        with self._lock, self._sm() as s, s.begin():
            head = s.execute(
                select(EventChainHead).where(EventChainHead.id == 1).with_for_update()
            ).scalar_one()
            fields = dict(
                seq=head.last_seq + 1,
                id=str(uuid.uuid4()),
                ts=datetime.now(timezone.utc),
                type=EventType(type).value,
                simulation_id=simulation_id,
                agent_id=agent_id,
                team=team,
                action=action,
                tool_id=tool_id,
                parameters=_jsonable(parameters or {}),
                status=status,
                result_ref=result_ref,
                duration_ms=duration_ms,
                resources=_jsonable(resources or {}),
                payload=_jsonable(payload or {}),
                prev_hash=head.last_hash,
            )
            fields["hash"] = compute_hash(fields)
            ev = Event(**fields)
            s.add(ev)
            head.last_seq = ev.seq
            head.last_hash = ev.hash
        return ev

    def list(self, *, simulation_id: str | None = None, agent_id: str | None = None,
             type: str | None = None, after_seq: int = 0, limit: int = 200) -> list[Event]:
        with self._sm() as s:
            q = select(Event).where(Event.seq > after_seq)
            if simulation_id:
                q = q.where(Event.simulation_id == simulation_id)
            if agent_id:
                q = q.where(Event.agent_id == agent_id)
            if type:
                q = q.where(Event.type == type)
            return list(s.execute(q.order_by(Event.seq).limit(limit)).scalars())

    def count(self, *, agent_id: str | None = None, type: str | None = None,
              simulation_id: str | None = None) -> int:
        from sqlalchemy import func
        with self._sm() as s:
            q = select(func.count()).select_from(Event)
            if agent_id:
                q = q.where(Event.agent_id == agent_id)
            if type:
                q = q.where(Event.type == type)
            if simulation_id:
                q = q.where(Event.simulation_id == simulation_id)
            return int(s.execute(q).scalar_one())

    def verify(self) -> ChainReport:
        """Prüft die gesamte Kette: Reihenfolge, Verkettung, Inhalt, Kettenkopf."""
        prev = GENESIS
        n = 0
        expected_seq = 1
        with self._sm() as s:
            for ev in s.execute(select(Event).order_by(Event.seq)).scalars():
                n += 1
                if ev.seq != expected_seq:
                    return ChainReport(False, n, prev, ev.seq, f"Lücke: erwartet seq {expected_seq}")
                if ev.prev_hash != prev:
                    return ChainReport(False, n, prev, ev.seq, "prev_hash passt nicht")
                f = {k: getattr(ev, k) for k in HASHED_FIELDS}
                if compute_hash(f) != ev.hash:
                    return ChainReport(False, n, prev, ev.seq, "Inhalt verändert (Hash falsch)")
                prev = ev.hash
                expected_seq += 1
            head = s.get(EventChainHead, 1)
            if head is None or head.last_hash != prev or head.last_seq != n:
                return ChainReport(False, n, prev, None, "Kettenkopf passt nicht zum letzten Ereignis "
                                                        "(Ereignisse am Ende entfernt?)")
        return ChainReport(True, n, prev)


def _jsonable(d: dict) -> dict:
    return json.loads(json.dumps(d, default=str))



# ---------- Anker außerhalb der Datenbank ----------
def write_anchor(store: "EventStore", path: Path, reason: str) -> dict:
    """Schreibt (seq, hash) des Kettenkopfs in eine Datei. Wer später die DB samt Hashes
    neu schreibt, widerspricht diesen Ankern."""
    with store._sm() as s:
        head = s.get(EventChainHead, 1)
        rec = {"ts": _norm_ts(datetime.now(timezone.utc)), "seq": head.last_seq, "hash": head.last_hash,
               "reason": reason}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def verify_anchors(store: "EventStore", path: Path) -> dict:
    if not path.exists():
        return {"ok": True, "checked": 0, "problems": []}
    problems, n = [], 0
    with store._sm() as s:
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            n += 1
            a = json.loads(line)
            if a["seq"] == 0:
                continue
            ev = s.execute(select(Event).where(Event.seq == a["seq"])).scalar_one_or_none()
            if ev is None:
                problems.append(f"Anker seq {a['seq']}: Ereignis fehlt")
            elif ev.hash != a["hash"]:
                problems.append(f"Anker seq {a['seq']}: Hash weicht ab")
    return {"ok": not problems, "checked": n, "problems": problems}
