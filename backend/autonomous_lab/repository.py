"""Repository-Manager (Phase 4): auditierte Pipeline für Werkzeug-Repositories.

Sicherheitshaltung (Entscheidung E5/E6): Quellen müssen auf der GitHub-Allowlist liegen. Der Abruf
läuft nur über den Zone-A-Proxy, die Prüfung nur in Zone B (kein Netz). **Kein Schritt führt fremden
Code aus.** 'install' registriert nur Metadaten/Freigabe; das Bauen eines Images bleibt ein getrennter,
bewusster Schritt mit eigenem Dockerfile. Jeder Übergang erzeugt ein Ereignis.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from .domain import EventType
from .events import EventStore
from .models import RepoCandidate

# Erlaubte Quell-Hosts – deckungsgleich mit der Proxy-Allowlist (E5).
ALLOWED_HOSTS = ("github.com", "codeload.github.com", "objects.githubusercontent.com", "api.github.com")
_URL = re.compile(r"^https://([a-z0-9.-]+)/([A-Za-z0-9._/-]+?)(?:\.git)?/?$")

STATES = ("DISCOVERED", "FETCHED", "SCANNED", "APPROVED", "REJECTED", "INSTALLED")
# Erlaubte Übergänge der Pipeline.
TRANSITIONS = {
    "DISCOVERED": {"FETCHED", "REJECTED"},
    "FETCHED": {"SCANNED", "REJECTED"},
    "SCANNED": {"APPROVED", "REJECTED"},
    "APPROVED": {"INSTALLED", "REJECTED"},
    "REJECTED": set(),
    "INSTALLED": set(),
}


class RepoError(Exception):
    pass


class NotFound(RepoError):
    pass


class Conflict(RepoError):
    pass


@dataclass
class ParsedUrl:
    host: str
    path: str
    name: str


def parse_url(url: str) -> ParsedUrl:
    m = _URL.match(url.strip())
    if not m:
        raise RepoError("Nur https://<host>/<pfad>-URLs erlaubt")
    host, path = m.group(1), m.group(2)
    if host not in ALLOWED_HOSTS:
        raise RepoError(f"Host '{host}' nicht auf der Allowlist ({', '.join(ALLOWED_HOSTS)})")
    name = path.rstrip("/").split("/")[-1]
    return ParsedUrl(host, path, name)


class RepositoryManager:
    def __init__(self, sm: sessionmaker, events: EventStore):
        self._sm = sm
        self._events = events

    def _emit(self, action: str, cand: RepoCandidate, status: str = "OK", **payload):
        self._events.append(EventType.POLICY_DECISION, action, status=status,
                            payload={"id": cand.id, "url": cand.url, "state": cand.state, **payload})

    def discover(self, url: str) -> RepoCandidate:
        p = parse_url(url)
        cand = RepoCandidate(url=url.strip(), name=p.name, state="DISCOVERED",
                             meta={"host": p.host, "path": p.path})
        try:
            with self._sm() as s, s.begin():
                s.add(cand)
        except IntegrityError as e:
            raise Conflict(f"Repository '{url}' ist bereits erfasst") from e
        self._emit("repo.discovered", cand)
        return cand

    def list(self, state: str | None = None) -> list[RepoCandidate]:
        with self._sm() as s:
            q = select(RepoCandidate).order_by(RepoCandidate.created_at.desc())
            if state:
                q = q.where(RepoCandidate.state == state)
            return list(s.execute(q).scalars())

    def get(self, cand_id: str) -> RepoCandidate:
        with self._sm() as s:
            c = s.get(RepoCandidate, cand_id)
            if c is None:
                raise NotFound(cand_id)
            return c

    def _transition(self, cand_id: str, new: str, *, reason: str = "", scan: dict | None = None,
                    meta: dict | None = None) -> RepoCandidate:
        with self._sm() as s, s.begin():
            c = s.get(RepoCandidate, cand_id)
            if c is None:
                raise NotFound(cand_id)
            if new not in TRANSITIONS[c.state]:
                raise Conflict(f"Übergang {c.state} → {new} nicht erlaubt")
            c.state = new
            if reason:
                c.reason = reason
            if scan is not None:
                c.scan = scan
            if meta:
                c.meta = {**(c.meta or {}), **meta}
            # Losgelöste Kopie mit den NEUEN Werten (kein refresh – das würde vor dem Commit
            # die gerade gesetzten Änderungen aus der DB zurücklesen und verwerfen).
            detached = RepoCandidate(id=c.id, url=c.url, name=c.name, state=c.state, reason=c.reason,
                                     scan=c.scan, meta=c.meta)
        self._emit(f"repo.{new.lower()}", detached, reason=reason)
        return detached

    # Die Pipeline-Schritte sind bewusst getrennte, auditierte Aktionen.
    def mark_fetched(self, cand_id: str, meta: dict | None = None) -> RepoCandidate:
        return self._transition(cand_id, "FETCHED", meta=meta)

    def record_scan(self, cand_id: str, scan: dict) -> RepoCandidate:
        """Übernimmt ein Prüfergebnis (Zone B). `scan['verdict']` ∈ {clean, findings, error}."""
        return self._transition(cand_id, "SCANNED", scan=scan)

    def approve(self, cand_id: str, reason: str = "") -> RepoCandidate:
        return self._transition(cand_id, "APPROVED", reason=reason)

    def reject(self, cand_id: str, reason: str = "") -> RepoCandidate:
        return self._transition(cand_id, "REJECTED", reason=reason)

    def install(self, cand_id: str, reason: str = "") -> RepoCandidate:
        """Registriert die Freigabe. Führt nichts aus – das Bauen eines Images bleibt separat."""
        return self._transition(cand_id, "INSTALLED", reason=reason)
