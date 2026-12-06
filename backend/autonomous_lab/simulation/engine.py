"""Simulations-Engine (Phase 5).

Baut ein Szenario zu einer laufenden, isolierten Umgebung auf (Netz + Ziele + Agenten), hält den
Zustand dauerhaft in der DB und bewertet die Lernziele (Objectives) ausschließlich aus echten Fakten
(TOOL_RESULT) – nie aus Behauptungen eines Agenten. Die autonomen Agenten-Schleifen kommen in Phase 6;
hier wird die Umgebung bereitgestellt und Werkzeugausführung Policy-geprüft ermöglicht.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from ..domain import AgentStatus, EventType
from ..events import EventStore
from ..models import Simulation, utcnow
from ..sandbox.manager import PreflightFailed, SandboxError, SandboxManager
from ..tools.executor import SimContext, ToolExecutor, ToolOutcome
from . import scenarios


class SimulationError(Exception):
    pass


class NotFound(SimulationError):
    pass


class Conflict(SimulationError):
    pass


@dataclass
class _AgentView:
    id: str
    name: str
    team: str
    role: str
    cpu_limit: float
    memory_limit_mb: int


def _result_facts(events: list) -> list[dict]:
    """Zieht aus TOOL_RESULT-Ereignissen die bewertbaren Fakten mit Kontext (Team, Ziel)."""
    out = []
    for e in events:
        if e.action != "tool.result" or e.status not in ("OK", "NONZERO_EXIT"):
            continue
        p = e.payload or {}
        out.append({"team": e.team, "target": p.get("target"), "facts": p.get("facts") or {},
                    "seq": e.seq, "tool_id": e.tool_id})
    return out


class SimulationEngine:
    def __init__(self, sm: sessionmaker, events: EventStore, sandbox: SandboxManager,
                 agents, tool_executor: ToolExecutor):
        self._sm = sm
        self.events = events
        self.sandbox = sandbox
        self.agents = agents
        self.tools = tool_executor

    # ---------------- Erstellen ----------------
    def create(self, *, scenario_id: str | None = None, custom: dict | None = None,
               name: str = "", agent_ids: list[str]) -> Simulation:
        if not agent_ids:
            raise SimulationError("Mindestens ein Agent nötig")
        try:
            scen = scenarios.from_dict(custom) if custom else scenarios.get(scenario_id or "")
        except scenarios.ScenarioError as e:
            raise SimulationError(str(e)) from e

        views = [self._agent_view(a) for a in agent_ids]            # prüft Existenz
        teams = {v.team for v in views}
        need = {o.team for o in scen.objectives}
        missing = need - teams
        if missing:
            raise SimulationError(f"Szenario braucht Agenten der Teams {sorted(need)}, "
                                  f"es fehlen: {sorted(missing)}")

        sim_id = f"sim-{secrets.token_hex(4)}"
        spec = {"scenario": scen.summary(), "agent_ids": agent_ids,
                "targets": {}, "agents": {}, "network": None}
        sim = Simulation(id=sim_id, name=name or scen.name, scenario=scen.id, state="CREATED", spec=spec)
        try:
            with self._sm() as s, s.begin():
                s.add(sim)
        except IntegrityError as e:
            raise Conflict("Simulations-ID-Kollision, bitte erneut versuchen") from e
        self.events.append(EventType.SIMULATION_EVENT, "simulation.created", simulation_id=sim_id,
                           status="CREATED", payload={"scenario": scen.id, "name": sim.name,
                                                      "agents": agent_ids})
        return self.get(sim_id)

    def _agent_view(self, agent_id: str) -> _AgentView:
        a = self.agents.get(agent_id)        # wirft agents.NotFound
        return _AgentView(a.id, a.name, a.team, a.role, a.cpu_limit, a.memory_limit_mb)

    # ---------------- Starten ----------------
    def start(self, sim_id: str) -> dict:
        sim = self._load(sim_id)
        if sim.state != "CREATED":
            raise Conflict(f"Simulation ist {sim.state}, Start nur aus CREATED")
        scen = scenarios.get(sim.scenario)
        views = [self._agent_view(a) for a in sim.spec["agent_ids"]]
        targets = scen.service_targets()
        self._set_state(sim_id, "PREFLIGHT")
        try:
            env = self.sandbox.start_simulation_env(sim_id, views, targets)
        except PreflightFailed as e:
            self._set_state(sim_id, "FAILED", result={"error": "Preflight fehlgeschlagen",
                                                       "failures": e.report.failures()[:20]})
            raise
        except (SandboxError, ValueError) as e:
            self._set_state(sim_id, "FAILED", result={"error": str(e)[:300]})
            raise SimulationError(str(e)) from e

        with self._sm() as s, s.begin():
            sim = s.get(Simulation, sim_id)
            sim.spec = {**sim.spec, "targets": env["targets"], "agents": env["agents"],
                        "network": env["network"]}
            sim.state = "RUNNING"
            sim.started_at = utcnow()
        # Agenten in den laufenden Zustand versetzen (best effort).
        for v in views:
            try:
                self.agents.set_status(v.id, AgentStatus.INITIALIZING, f"Simulation {sim_id}")
            except Exception:  # noqa: BLE001 – Statusfehler darf den Start nicht kippen
                pass
        self.events.append(EventType.SIMULATION_EVENT, "simulation.started", simulation_id=sim_id,
                           status="RUNNING", payload={"targets": env["targets"]})
        return {"id": sim_id, "state": "RUNNING", "targets": env["targets"], "agents": env["agents"]}

    # ---------------- Werkzeug in der Simulation ----------------
    def context(self, sim: Simulation, agent_id: str) -> SimContext:
        container = (sim.spec.get("agents") or {}).get(agent_id)
        if not container:
            raise Conflict(f"Agent {agent_id} ist nicht Teil der laufenden Simulation")
        return SimContext(simulation_id=sim.id, agent_container=container,
                          targets=sim.spec.get("targets") or {})

    def run_tool(self, sim_id: str, agent_id: str, tool_id: str, params: dict) -> ToolOutcome:
        sim = self._load(sim_id)
        if sim.state != "RUNNING":
            raise Conflict(f"Simulation ist {sim.state}, Werkzeuge laufen nur im Zustand RUNNING")
        if agent_id not in (sim.spec.get("agent_ids") or []):
            raise Conflict("Agent gehört nicht zu dieser Simulation")
        ctx = self.context(sim, agent_id)
        return self.tools.execute(agent_id, tool_id, params, ctx)

    # ---------------- Bewertung ----------------
    def evaluate(self, sim_id: str, *, persist: bool = True) -> dict:
        sim = self._load(sim_id)
        scen = scenarios.get(sim.scenario)
        evs = self.events.list(simulation_id=sim_id, type=EventType.TOOL_RESULT.value, limit=1000)
        facts = _result_facts(evs)
        results = []
        red = blue = 0
        for o in scen.objectives:
            met, by = self._objective_met(o, facts)
            if met:
                if o.team == "RED":
                    red += o.points
                else:
                    blue += o.points
            results.append({"id": o.id, "team": o.team, "kind": o.kind, "description": o.description,
                            "points": o.points, "met": met, "met_by_seq": by})
        total_red = sum(o.points for o in scen.objectives if o.team == "RED")
        total_blue = sum(o.points for o in scen.objectives if o.team == "BLUE")
        result = {"objectives": results, "red_score": red, "blue_score": blue,
                  "total_red": total_red, "total_blue": total_blue,
                  "met": sum(1 for r in results if r["met"]), "of": len(results)}
        if persist:
            with self._sm() as s, s.begin():
                row = s.get(Simulation, sim_id)
                row.result = {**(row.result or {}), **result}
        return result

    @staticmethod
    def _objective_met(o, facts: list[dict]) -> tuple[bool, int | None]:
        tgt = o.params.get("target")
        for f in facts:
            if f["team"] != o.team:
                continue
            fa = f["facts"]
            kind = fa.get("kind")
            if o.kind == "red_host_up" and kind == "host_state" and f["target"] == tgt and fa.get("up"):
                return True, f["seq"]
            if o.kind in ("red_open_port", "blue_port_inventory") and kind == "open_ports" \
                    and f["target"] == tgt:
                if o.kind == "blue_port_inventory":
                    return True, f["seq"]
                if any(p.get("port") == o.params.get("port") for p in fa.get("open_ports", [])):
                    return True, f["seq"]
            if o.kind == "red_http_detect" and kind == "http" and f["target"] == tgt \
                    and fa.get("status") is not None:
                if "status" not in o.params or fa.get("status") == o.params["status"]:
                    return True, f["seq"]
            if o.kind == "blue_capture" and kind == "capture" \
                    and fa.get("conversations", 0) >= o.params.get("min_conversations", 1):
                return True, f["seq"]
        return False, None

    # ---------------- Stoppen ----------------
    def stop(self, sim_id: str, *, reason: str = "beendet") -> dict:
        sim = self._load(sim_id)
        if sim.state in ("COMPLETED", "STOPPED", "FAILED"):
            return {"id": sim_id, "state": sim.state, "result": sim.result}
        result = self.evaluate(sim_id, persist=True) if sim.state == "RUNNING" else {}
        self.sandbox.teardown_simulation(sim_id)
        final_state = "COMPLETED" if sim.state == "RUNNING" else "STOPPED"
        with self._sm() as s, s.begin():
            row = s.get(Simulation, sim_id)
            row.state = final_state
            row.ended_at = utcnow()
            row.result = {**(row.result or {}), "stopped_reason": reason}
        for aid in sim.spec.get("agent_ids") or []:
            try:
                self.agents.set_status(aid, AgentStatus.COMPLETED, f"Simulation {sim_id} {final_state}")
            except Exception:  # noqa: BLE001
                pass
        self.events.append(EventType.SIMULATION_EVENT, "simulation.stopped", simulation_id=sim_id,
                           status=final_state, payload={"reason": reason, "result": result})
        return {"id": sim_id, "state": final_state, "result": self.get(sim_id).result}

    # ---------------- Lesen ----------------
    def _load(self, sim_id: str) -> Simulation:
        with self._sm() as s:
            row = s.get(Simulation, sim_id)
            if row is None:
                raise NotFound(sim_id)
            return row

    def get(self, sim_id: str) -> Simulation:
        return self._load(sim_id)

    def list(self, state: str | None = None) -> list[Simulation]:
        with self._sm() as s:
            q = select(Simulation).order_by(Simulation.created_at.desc())
            if state:
                q = q.where(Simulation.state == state)
            return list(s.execute(q).scalars())

    def _set_state(self, sim_id: str, state: str, result: dict | None = None):
        with self._sm() as s, s.begin():
            row = s.get(Simulation, sim_id)
            row.state = state
            if result is not None:
                row.result = {**(row.result or {}), **result}

    def to_dict(self, sim: Simulation) -> dict:
        return {"id": sim.id, "name": sim.name, "scenario": sim.scenario, "state": sim.state,
                "spec": sim.spec, "result": sim.result,
                "created_at": sim.created_at.isoformat() if sim.created_at else None,
                "started_at": sim.started_at.isoformat() if sim.started_at else None,
                "ended_at": sim.ended_at.isoformat() if sim.ended_at else None}
