"""Performance-Auswertung (Phase 6).

Wertet eine Simulation aus den **Ereignissen** aus (einzige Wahrheit). Punkte/Erfolg stammen aus
validierten Fakten, nicht aus Agenten-Behauptungen. Die Auswertung trennt sauber:
  - AGENT_CLAIM  = Vorschläge/Behauptungen (nur Aktivität, keine Wertung)
  - POLICY_DECISION = Freigaben/Ablehnungen der White-Team-Policy
  - TOOL_RESULT  = echte Fakten (Grundlage der Lernziel-Bewertung)
  - MODEL_CALL   = Modellnutzung (Dauer, Tokens)
"""
from __future__ import annotations

from collections import defaultdict

from ..domain import EventType
from ..events import EventStore


class PerformanceEngine:
    def __init__(self, sm, events: EventStore, engine):
        self._sm = sm
        self.events = events
        self.engine = engine

    def simulation_report(self, sim_id: str) -> dict:
        sim = self.engine.get(sim_id)                       # wirft NotFound
        evs = self.events.list(simulation_id=sim_id, limit=1000)
        agent_ids = list(sim.spec.get("agent_ids") or [])
        names = {a.id: a for a in self.engine.agents.list()}

        per = {aid: _blank_agent(names.get(aid)) for aid in agent_ids}
        for e in evs:
            a = per.get(e.agent_id)
            if a is None:
                continue
            if e.type == EventType.AGENT_CLAIM.value:
                a["claims"] += 1
            elif e.type == EventType.POLICY_DECISION.value and e.action == "tool.policy":
                a["allowed" if e.status == "ALLOWED" else "denied"] += 1
            elif e.type == EventType.TOOL_EXECUTION.value:
                a["tool_calls"] += 1
            elif e.type == EventType.TOOL_RESULT.value and e.action == "tool.result":
                a["results"][e.status] = a["results"].get(e.status, 0) + 1
                facts = (e.payload or {}).get("facts") or {}
                if facts.get("kind") == "open_ports":
                    a["open_ports_found"] += facts.get("count", 0)
            elif e.type == EventType.MODEL_CALL.value:
                a["model_calls"] += 1
                a["_dur"].append(e.duration_ms or 0)
                res = e.resources or {}
                a["prompt_tokens"] += int(res.get("prompt_tokens") or 0)
                a["completion_tokens"] += int(res.get("completion_tokens") or 0)

        agents_out = []
        for aid in agent_ids:
            a = per[aid]
            durs = a.pop("_dur")
            a["avg_model_ms"] = round(sum(durs) / len(durs), 1) if durs else 0
            agents_out.append(a)

        result = self.engine.evaluate(sim_id, persist=False)
        # Welches Team hat gemessen „gewonnen" (höherer Anteil erreichter eigener Lernziele)?
        rr = _ratio(result["red_score"], result["total_red"])
        br = _ratio(result["blue_score"], result["total_blue"])
        winner = "RED" if rr > br else "BLUE" if br > rr else "unentschieden"

        autorun = next((e.payload for e in reversed(evs)
                        if e.action == "simulation.autorun_finished"), None)
        return {
            "simulation": {"id": sim.id, "name": sim.name, "scenario": sim.scenario, "state": sim.state},
            "scores": {"red": result["red_score"], "blue": result["blue_score"],
                       "total_red": result["total_red"], "total_blue": result["total_blue"],
                       "red_ratio": rr, "blue_ratio": br, "winner": winner},
            "objectives": result["objectives"],
            "objectives_met": result["met"], "objectives_total": result["of"],
            "agents": agents_out,
            "events_total": len(evs),
            "autorun": autorun,
        }

    def overview(self) -> dict:
        sims = self.engine.list()
        by_state: dict[str, int] = defaultdict(int)
        wins = {"RED": 0, "BLUE": 0, "unentschieden": 0}
        total_red = total_blue = 0
        for s in sims:
            by_state[s.state] += 1
            res = s.result or {}
            total_red += int(res.get("red_score") or 0)
            total_blue += int(res.get("blue_score") or 0)
            if s.state in ("COMPLETED", "STOPPED"):
                rr = _ratio(res.get("red_score", 0), res.get("total_red", 0))
                br = _ratio(res.get("blue_score", 0), res.get("total_blue", 0))
                wins["RED" if rr > br else "BLUE" if br > rr else "unentschieden"] += 1
        return {"simulations": len(sims), "by_state": dict(by_state), "wins": wins,
                "points": {"red": total_red, "blue": total_blue}}


def _blank_agent(agent) -> dict:
    return {"agent_id": getattr(agent, "id", None), "name": getattr(agent, "name", "?"),
            "team": getattr(agent, "team", None), "role": getattr(agent, "role", None),
            "claims": 0, "allowed": 0, "denied": 0, "tool_calls": 0,
            "results": {}, "open_ports_found": 0,
            "model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "_dur": []}


def _ratio(score, total) -> float:
    return round((score or 0) / total, 3) if total else 0.0
