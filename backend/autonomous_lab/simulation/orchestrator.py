"""Red-vs-Blue-Orchestrierung (Phase 6).

Autonome Agenten-Schleife: Das Modell schlägt **einen** nächsten Schritt als strukturiertes JSON vor
(Werkzeug + Parameter). Dieser Vorschlag ist eine Behauptung (AGENT_CLAIM) und zählt nichts. Erst die
deterministische White-Team-Policy (Phase 4) entscheidet und führt aus; nur das echte Werkzeugergebnis
(TOOL_RESULT) ist ein Fakt und kann Lernziele erfüllen. Die Schleife ist streng begrenzt (Runden,
Werkzeug-Budget, Zeit) und hält bei Not-Aus/Scheduler-Stopp sofort an.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

from ..domain import AgentStatus, EventType
from ..tools import registry as tool_registry
from .engine import Conflict

_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


@dataclass
class Action:
    kind: str                       # "tool" | "stop" | "invalid"
    tool_id: str | None = None
    params: dict = field(default_factory=dict)
    note: str = ""
    error: str = ""


def parse_action(content: str) -> Action:
    """Liest den Modellvorschlag. Tolerant gegenüber Code-Fences und Zusatztext."""
    if not content or not content.strip():
        return Action("invalid", error="leere Antwort")
    text = content.strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    else:
        # erstes JSON-Objekt herausschneiden
        a, b = text.find("{"), text.rfind("}")
        if a != -1 and b > a:
            text = text[a:b + 1]
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError) as e:
        return Action("invalid", error=f"kein gültiges JSON: {e}")
    if not isinstance(data, dict):
        return Action("invalid", error="JSON ist kein Objekt")
    if data.get("done") is True or data.get("action") == "done":
        return Action("stop", note=str(data.get("note", ""))[:300])
    tool = data.get("tool") or data.get("tool_id")
    if not tool:
        return Action("stop", note="kein Werkzeug genannt")
    params = data.get("params") or data.get("parameters") or {}
    if not isinstance(params, dict):
        return Action("invalid", error="params ist kein Objekt")
    return Action("tool", tool_id=str(tool), params=params, note=str(data.get("reason", ""))[:300])


class RedBlueOrchestrator:
    """`model_fn(model, messages, agent, sim_id) -> content:str` wird injiziert (Scheduler oder Test-Fake)."""

    def __init__(self, engine, model_fn):
        self.engine = engine
        self.events = engine.events
        self.agents = engine.agents
        self.model_fn = model_fn

    # ---------------- Zustand → Prompt ----------------
    def _team_facts(self, sim_id: str, team: str) -> list[dict]:
        evs = self.events.list(simulation_id=sim_id, type=EventType.TOOL_RESULT.value, limit=1000)
        out = []
        for e in evs:
            if e.team != team or e.action != "tool.result":
                continue
            p = e.payload or {}
            out.append({"tool": e.tool_id, "target": p.get("target"), "facts": p.get("facts") or {}})
        return out[-20:]

    _KIND_DE = {"target": "Name eines Simulationsziels", "int": "ganze Zahl", "str": "Text",
                "enum": "Auswahl", "bool": "true/false"}

    def _tools_help(self, team: str, permissions: list[str]) -> list[dict]:
        out = []
        for tid in permissions:
            try:
                spec = tool_registry.get(tid)
            except tool_registry.ToolError:
                continue
            if team not in spec.teams:
                continue
            params = []
            for p in spec.params:
                typ = self._KIND_DE.get(p.kind, p.kind)
                if p.choices:
                    typ += " aus " + "/".join(p.choices)
                info = {"name": p.name, "typ": typ, "pflicht": p.required}
                if p.help:
                    info["hinweis"] = p.help           # echte Beispiele, z. B. "22,80,443 oder 1-1024"
                if not p.required and p.default is not None:
                    info["standard_wenn_weggelassen"] = p.default
                params.append(info)
            out.append({"tool": spec.id, "zweck": spec.description, "parameter": params})
        return out

    def _messages(self, agent, sim) -> list[dict]:
        scen = sim.spec["scenario"]
        targets = list((sim.spec.get("targets") or {}).keys())
        objectives = [o for o in scen["objectives"] if o["team"] == agent.team]
        facts = self._team_facts(sim.id, agent.team)
        tools = self._tools_help(agent.team, agent.tool_permissions or [])
        sys = (agent.system_prompt or "").strip() or (
            f"Du bist ein {agent.role}-Agent im {agent.team}-Team einer isolierten Cyber-Range-Übung.")
        rules = (
            "Regeln: Du handelst ausschließlich über registrierte Werkzeuge gegen die genannten "
            "Simulationsziele (nur deren Namen verwenden, keine IPs/Hosts). Antworte mit GENAU EINEM "
            "JSON-Objekt und sonst nichts: {\"tool\": \"<werkzeug-id>\", \"params\": {…}, \"reason\": \"…\"}. "
            "Setze für 'params' echte Werte ein (siehe 'hinweis'/'standard_wenn_weggelassen' je Parameter), "
            "niemals den Typnamen. Optionale Parameter darfst du weglassen – dann gilt der Standard. "
            "Beispiel: {\"tool\": \"recon.port_scan\", \"params\": {\"target\": \"web01\", \"ports\": \"8080\"}}. "
            "Wenn alle deine Lernziele erfüllt sind oder du nicht weiterkommst: {\"done\": true, \"note\": \"…\"}.")
        state = {
            "ziele": targets,
            "deine_lernziele": [{"id": o["id"], "beschreibung": o["description"]} for o in objectives],
            "verfuegbare_werkzeuge": tools,
            "bisherige_fakten": facts,
        }
        user = f"{rules}\n\nAktueller Stand:\n{json.dumps(state, ensure_ascii=False, indent=2)}\n\nDein nächster Schritt (nur JSON):"
        return [{"role": "system", "content": sys}, {"role": "user", "content": user}]

    # ---------------- Ein Schritt ----------------
    async def step(self, sim_id: str, agent_id: str) -> dict:
        sim = self.engine.get(sim_id)
        agent = self.agents.get(agent_id)
        messages = self._messages(agent, sim)
        content = await self.model_fn(agent.model, messages, agent, sim_id)
        action = parse_action(content or "")

        # Modellvorschlag als Behauptung protokollieren (zählt nichts).
        self.events.append(EventType.AGENT_CLAIM, "agent.proposed_action", agent_id=agent.id,
                           team=agent.team, simulation_id=sim_id,
                           payload={"kind": action.kind, "tool": action.tool_id, "params": action.params,
                                    "note": action.note or action.error})
        if action.kind == "stop":
            return {"kind": "stop", "note": action.note}
        if action.kind == "invalid":
            return {"kind": "invalid", "error": action.error}

        # Deterministische Ausführung über Policy + Sandbox.
        outcome = self.engine.run_tool(sim_id, agent_id, action.tool_id, action.params)
        return {"kind": "tool", "tool_id": action.tool_id, "allowed": outcome.allowed,
                "reason": outcome.reason, "facts": outcome.facts}

    # ---------------- Autonomer Lauf ----------------
    async def autorun(self, sim_id: str, *, max_rounds: int = 6, max_steps: int = 40,
                      stop_check=None) -> dict:
        """Round-robin über die Agenten, bis alle Lernziele erfüllt sind oder ein Limit greift.
        `stop_check()` (optional) liefert True, wenn sofort abgebrochen werden soll (Not-Aus/Halt)."""
        sim = self.engine.get(sim_id)
        if sim.state != "RUNNING":
            raise Conflict(f"Simulation ist {sim.state}, autorun nur bei RUNNING")
        agent_ids = list(sim.spec.get("agent_ids") or [])
        for aid in agent_ids:
            try:
                self.agents.set_status(aid, AgentStatus.THINKING, f"autorun {sim_id}")
            except Exception:  # noqa: BLE001
                pass
        steps = 0
        rounds = 0
        stopped = set()
        t0 = time.monotonic()
        self.events.append(EventType.SIMULATION_EVENT, "simulation.autorun_started", simulation_id=sim_id,
                           status="RUNNING", payload={"max_rounds": max_rounds, "max_steps": max_steps})
        reason = "max_rounds"
        while rounds < max_rounds and steps < max_steps:
            rounds += 1
            for aid in agent_ids:
                if aid in stopped:
                    continue
                if stop_check and stop_check():
                    reason = "abgebrochen"
                    rounds = max_rounds
                    break
                if steps >= max_steps:
                    reason = "max_steps"
                    break
                steps += 1
                try:
                    out = await self.step(sim_id, aid)
                except Exception as e:  # noqa: BLE001 – ein Agentenfehler darf den Lauf nicht kippen
                    self.events.append(EventType.SYSTEM_EVENT, "agent.step_error", agent_id=aid,
                                       simulation_id=sim_id, status="ERROR", payload={"error": str(e)[:300]})
                    continue
                if out["kind"] == "stop":
                    stopped.add(aid)
            res = self.engine.evaluate(sim_id)
            if res["met"] == res["of"]:
                reason = "alle_lernziele_erfuellt"
                break
            if len(stopped) == len(agent_ids):
                reason = "alle_agenten_fertig"
                break
        result = self.engine.evaluate(sim_id)
        for aid in agent_ids:
            try:
                self.agents.set_status(aid, AgentStatus.ANALYZING, "autorun beendet")
            except Exception:  # noqa: BLE001
                pass
        summary = {"rounds": rounds, "steps": steps, "reason": reason,
                   "duration_s": round(time.monotonic() - t0, 1), "result": result}
        self.events.append(EventType.SIMULATION_EVENT, "simulation.autorun_finished", simulation_id=sim_id,
                           status="OK", payload=summary)
        return summary
