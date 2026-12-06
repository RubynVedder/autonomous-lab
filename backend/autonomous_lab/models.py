import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    team: Mapped[str] = mapped_column(String(10), index=True)
    role: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(200))
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    role_description: Mapped[str] = mapped_column(Text, default="")
    # Werkzeug-IDs, die der Agent benutzen darf. Nur die Control Plane ändert das.
    tool_permissions: Mapped[list] = mapped_column(JSON, default=list)
    cpu_limit: Mapped[float] = mapped_column(Float, default=1.0)
    memory_limit_mb: Mapped[int] = mapped_column(Integer, default=1024)
    max_tool_calls: Mapped[int] = mapped_column(Integer, default=50)
    time_budget_s: Mapped[int] = mapped_column(Integer, default=1800)
    status: Mapped[str] = mapped_column(String(20), default="IDLE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Event(Base):
    """Append-only. Jede Zeile enthält den Hash der vorherigen (Hashkette)."""
    __tablename__ = "events"

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    id: Mapped[str] = mapped_column(String(36), unique=True, default=_uuid)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    type: Mapped[str] = mapped_column(String(30), index=True)
    simulation_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    team: Mapped[str | None] = mapped_column(String(10), nullable=True)
    action: Mapped[str] = mapped_column(String(200))
    tool_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    parameters: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(30), default="OK")
    result_ref: Mapped[str | None] = mapped_column(String(300), nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    resources: Mapped[dict] = mapped_column(JSON, default=dict)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class EventChainHead(Base):
    """Eine Zeile (id=1). Wird beim Anhängen gesperrt → Kette bleibt lückenlos."""
    __tablename__ = "event_chain_head"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_seq: Mapped[int] = mapped_column(BigInteger)
    last_hash: Mapped[str] = mapped_column(String(64))


class ModelCallStat(Base):
    __tablename__ = "model_call_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    model: Mapped[str] = mapped_column(String(200), index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    ok: Mapped[bool] = mapped_column(default=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    queue_wait_ms: Mapped[float] = mapped_column(Float, default=0)
    duration_ms: Mapped[float] = mapped_column(Float, default=0)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)


class RepoCandidate(Base):
    """Kandidat für ein Werkzeug-Repository. Durchläuft eine auditierte Pipeline; nichts wird
    automatisch ausgeführt – jeder Schritt ist eine protokollierte Entscheidung."""
    __tablename__ = "repo_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    url: Mapped[str] = mapped_column(String(300), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    # DISCOVERED → FETCHED → SCANNED → APPROVED/REJECTED → INSTALLED
    state: Mapped[str] = mapped_column(String(20), default="DISCOVERED", index=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    scan: Mapped[dict] = mapped_column(JSON, default=dict)      # Ergebnis der Zone-B-Prüfung
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Simulation(Base):
    """Eine Red-vs-Blue-Simulation (Phase 5/6). Zustand und Ergebnis liegen dauerhaft in der DB."""
    __tablename__ = "simulations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    scenario: Mapped[str] = mapped_column(String(80), index=True)
    # CREATED → PREFLIGHT → RUNNING → COMPLETED/FAILED/STOPPED
    state: Mapped[str] = mapped_column(String(20), default="CREATED", index=True)
    spec: Mapped[dict] = mapped_column(JSON, default=dict)      # Ziele, Agenten, Ziele/Objectives
    result: Mapped[dict] = mapped_column(JSON, default=dict)    # Punktestand, Zeiten, Zusammenfassung
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SystemState(Base):
    """Dauerhafter Systemzustand (z. B. EMERGENCY_STOP überlebt Neustarts)."""
    __tablename__ = "system_state"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
