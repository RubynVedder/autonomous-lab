"""Tool Execution Manager (Phase 4).

Einziger Weg, auf dem ein Werkzeug je ausgeführt wird. Ablauf für jeden Wunsch:
  1. White-Team-Policy entscheidet deterministisch (policy.py) → POLICY_DECISION-Ereignis.
  2. Nur bei Freigabe: Kommando IN der Agenten-Sandbox ausführen (Zone C) → TOOL_EXECUTION.
  3. Ausgabe zu Fakten auswerten (findings.py) → TOOL_RESULT (die Grundlage für Bewertung).

Der Agent erhält nie das Kommando selbst in die Hand – er nennt nur Werkzeug-ID + Parameter.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field

from ..domain import EventType
from ..events import EventStore
from ..sandbox.manager import SandboxError, SandboxManager
from . import findings
from .policy import Decision, ToolRequest, WhiteTeamPolicy


@dataclass
class SimContext:
    """Was der Executor über die laufende Simulation des Agenten wissen muss."""
    simulation_id: str
    agent_container: str            # Name des laufenden Agenten-Containers (Ausführungsort)
    targets: dict[str, str] = field(default_factory=dict)   # Zielname → simulationsinterne IP


@dataclass
class ToolOutcome:
    allowed: bool
    tool_id: str
    reason: str
    exit_code: int | None = None
    timed_out: bool = False
    duration_s: float | None = None
    stdout: str = ""
    stderr: str = ""
    facts: dict = field(default_factory=lambda: {"kind": "none"})
    target: str | None = None
    argv: list[str] = field(default_factory=list)


class ToolExecutor:
    def __init__(self, events: EventStore, sandbox: SandboxManager, agents,
                 policy: WhiteTeamPolicy | None = None,
                 rate_max: int = 30, rate_window_s: float = 60.0, clock=time.monotonic):
        self.events = events
        self.sandbox = sandbox
        self.agents = agents
        self.policy = policy or WhiteTeamPolicy()
        # Rate-Limit gegen Flooding: höchstens rate_max Ausführungen je Agent im Fenster rate_window_s.
        self.rate_max = rate_max
        self.rate_window_s = rate_window_s
        self._clock = clock
        self._recent: dict[str, deque] = defaultdict(deque)

    def _rate_limited(self, agent_id: str) -> bool:
        if self.rate_max <= 0:
            return False
        now = self._clock()
        dq = self._recent[agent_id]
        while dq and now - dq[0] > self.rate_window_s:
            dq.popleft()
        return len(dq) >= self.rate_max

    def _rate_record(self, agent_id: str) -> None:
        self._recent[agent_id].append(self._clock())

    def _decide(self, agent, tool_id: str, params: dict, ctx: SimContext) -> Decision:
        used = self.events.count(agent_id=agent.id, type=EventType.TOOL_EXECUTION.value)
        req = ToolRequest(
            agent_id=agent.id, team=agent.team, tool_id=tool_id, params=params or {},
            permissions=tuple(agent.tool_permissions or ()),
            used_calls=used, max_calls=agent.max_tool_calls,
        )
        return self.policy.evaluate(req, ctx.targets)

    def execute(self, agent_id: str, tool_id: str, params: dict, ctx: SimContext) -> ToolOutcome:
        agent = self.agents.get(agent_id)          # wirft NotFound → vom API-Layer behandelt
        decision = self._decide(agent, tool_id, params, ctx)

        self.events.append(
            EventType.POLICY_DECISION, "tool.policy", agent_id=agent.id, team=agent.team,
            simulation_id=ctx.simulation_id, tool_id=tool_id,
            status="ALLOWED" if decision.allowed else "DENIED",
            payload=decision.as_event_payload(),
        )
        if not decision.allowed:
            return ToolOutcome(False, tool_id, decision.reason, target=decision.target_name)

        # Rate-Limit (gegen Netzüberlastung/Flooding): zählt nur tatsächlich freigegebene Ausführungen.
        if self._rate_limited(agent.id):
            self.events.append(
                EventType.SECURITY_EVENT, "tool.rate_limited", agent_id=agent.id, team=agent.team,
                simulation_id=ctx.simulation_id, tool_id=tool_id, status="DENIED",
                payload={"limit": self.rate_max, "window_s": self.rate_window_s})
            return ToolOutcome(False, tool_id,
                               f"Rate-Limit erreicht (max {self.rate_max} Werkzeugausführungen/"
                               f"{int(self.rate_window_s)}s)", target=decision.target_name)
        self._rate_record(agent.id)

        spec = decision.spec
        self.events.append(
            EventType.TOOL_EXECUTION, "tool.exec", agent_id=agent.id, team=agent.team,
            simulation_id=ctx.simulation_id, tool_id=tool_id, status="STARTED",
            parameters={"params": decision.params, "target": decision.target_name, "argv": decision.argv},
        )
        try:
            if spec.sensor:
                run = self.sandbox.run_sensor(ctx.simulation_id)
            else:
                run = self.sandbox.exec_tool(ctx.agent_container, decision.argv, timeout_s=spec.timeout_s)
        except SandboxError as e:
            self.events.append(
                EventType.TOOL_RESULT, "tool.result", agent_id=agent.id, team=agent.team,
                simulation_id=ctx.simulation_id, tool_id=tool_id, status="ERROR",
                payload={"error": str(e)[:300]})
            return ToolOutcome(True, tool_id, f"Ausführung fehlgeschlagen: {e}", target=decision.target_name,
                               argv=decision.argv)

        facts = findings.parse(tool_id, run["stdout"])
        status = "TIMEOUT" if run["timed_out"] else ("OK" if run["exit_code"] == 0 else "NONZERO_EXIT")
        self.events.append(
            EventType.TOOL_RESULT, "tool.result", agent_id=agent.id, team=agent.team,
            simulation_id=ctx.simulation_id, tool_id=tool_id, status=status,
            duration_ms=(run["duration_s"] or 0) * 1000,
            payload={"exit_code": run["exit_code"], "timed_out": run["timed_out"], "facts": facts,
                     "target": decision.target_name,
                     "stdout_head": run["stdout"][:4000], "stderr_head": run["stderr"][:1000]},
        )
        return ToolOutcome(
            True, tool_id, status, exit_code=run["exit_code"], timed_out=run["timed_out"],
            duration_s=run["duration_s"], stdout=run["stdout"], stderr=run["stderr"],
            facts=facts, target=decision.target_name, argv=decision.argv,
        )

    def preview(self, agent_id: str, tool_id: str, params: dict, ctx: SimContext) -> dict:
        """Trockenlauf: zeigt die Policy-Entscheidung, ohne etwas auszuführen (für UI/Tests)."""
        agent = self.agents.get(agent_id)
        d = self._decide(agent, tool_id, params, ctx)
        return {**asdict(ToolOutcome(d.allowed, tool_id, d.reason, target=d.target_name, argv=d.argv))}
