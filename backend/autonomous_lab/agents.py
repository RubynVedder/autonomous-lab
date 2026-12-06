"""Agentenverwaltung. Jede Änderung erzeugt ein Ereignis."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from .domain import AgentStatus, EventType, can_transition
from .events import EventStore
from .models import Agent
from .schemas import AgentCreate, AgentUpdate


class AgentError(Exception):
    pass


class NotFound(AgentError):
    pass


class Conflict(AgentError):
    pass


class AgentService:
    def __init__(self, sm: sessionmaker, events: EventStore):
        self._sm = sm
        self._events = events

    def create(self, data: AgentCreate) -> Agent:
        agent = Agent(**data.model_dump(), status=AgentStatus.IDLE.value)
        try:
            with self._sm() as s, s.begin():
                s.add(agent)
        except IntegrityError as e:
            raise Conflict(f"Agentenname '{data.name}' existiert schon") from e
        self._events.append(EventType.SYSTEM_EVENT, "agent.created", agent_id=agent.id,
                            team=agent.team, payload=data.model_dump(mode="json"))
        return agent

    def get(self, agent_id: str) -> Agent:
        with self._sm() as s:
            a = s.get(Agent, agent_id)
            if a is None:
                raise NotFound(agent_id)
            return a

    def list(self, team: str | None = None) -> list[Agent]:
        with self._sm() as s:
            q = select(Agent).order_by(Agent.team, Agent.name)
            if team:
                q = q.where(Agent.team == team)
            return list(s.execute(q).scalars())

    def update(self, agent_id: str, data: AgentUpdate) -> Agent:
        changes = data.model_dump(exclude_unset=True, exclude_none=True)
        with self._sm() as s, s.begin():
            a = s.get(Agent, agent_id)
            if a is None:
                raise NotFound(agent_id)
            if a.status not in (AgentStatus.IDLE, AgentStatus.COMPLETED, AgentStatus.FAILED,
                                AgentStatus.BLOCKED):
                raise Conflict(f"Agent ist {a.status}; Änderung nur im Ruhezustand")
            before = {k: getattr(a, k) for k in changes}
            for k, v in changes.items():
                setattr(a, k, v)
        self._events.append(EventType.SYSTEM_EVENT, "agent.updated", agent_id=agent_id, team=a.team,
                            payload={"before": before, "after": changes})
        return a

    def set_status(self, agent_id: str, new: AgentStatus, reason: str = "") -> Agent:
        with self._sm() as s, s.begin():
            a = s.execute(select(Agent).where(Agent.id == agent_id).with_for_update()).scalar_one_or_none()
            if a is None:
                raise NotFound(agent_id)
            old = AgentStatus(a.status)
            if not can_transition(old, new):
                raise Conflict(f"Statuswechsel {old} → {new} nicht erlaubt")
            a.status = new.value
        self._events.append(EventType.SYSTEM_EVENT, "agent.status", agent_id=agent_id, team=a.team,
                            payload={"from": old.value, "to": new.value, "reason": reason})
        return a

    def delete(self, agent_id: str) -> None:
        with self._sm() as s, s.begin():
            a = s.get(Agent, agent_id)
            if a is None:
                raise NotFound(agent_id)
            if a.status not in (AgentStatus.IDLE, AgentStatus.COMPLETED, AgentStatus.FAILED,
                                AgentStatus.BLOCKED):
                raise Conflict("Nur ruhende Agenten können gelöscht werden")
            team = a.team
            s.delete(a)
        # Ereignisse des Agenten bleiben erhalten (append-only).
        self._events.append(EventType.SYSTEM_EVENT, "agent.deleted", agent_id=agent_id, team=team)
