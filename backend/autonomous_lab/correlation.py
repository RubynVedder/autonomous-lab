"""Angriffskorrelation (DEF-005).

Verknüpft mehrere Einzelereignisse zu zusammenhängenden Angriffsketten – rein aus der echten,
verketteten Ereignis-Historie, nicht aus Behauptungen. Erkennt u. a. wiederholte unautorisierte
Zugriffe, Aufklärungsketten (Host→Ports→HTTP), koordinierte Zugriffe mehrerer Agenten auf ein Ziel
und Flooding (Rate-Limit-Treffer).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from .domain import EventType


@dataclass
class AttackChain:
    pattern: str
    title: str
    severity: str                 # critical | high | medium | low
    detail: str
    agents: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)
    event_seqs: list[int] = field(default_factory=list)
    first_seq: int | None = None
    last_seq: int | None = None


_SEV = {"critical": 4, "high": 3, "medium": 2, "low": 1}


class Correlator:
    def __init__(self, events):
        self.events = events

    def analyze(self, simulation_id: str | None = None, limit: int = 2000) -> dict:
        evs = self.events.list(simulation_id=simulation_id, limit=limit)
        chains: list[AttackChain] = []
        chains += self._repeated_denied(evs)
        chains += self._recon_chains(evs)
        chains += self._coordinated(evs)
        chains += self._flooding(evs)
        chains.sort(key=lambda c: (-_SEV.get(c.severity, 0), c.first_seq or 0))
        by_sev: dict[str, int] = defaultdict(int)
        for c in chains:
            by_sev[c.severity] += 1
        return {"chains": [asdict(c) for c in chains],
                "summary": {"chains": len(chains), "by_severity": dict(by_sev),
                            "agents_involved": sorted({a for c in chains for a in c.agents})}}

    # ---------------- Muster ----------------
    @staticmethod
    def _mk(pattern, title, severity, detail, agents, targets, seqs) -> AttackChain:
        seqs = sorted(seqs)
        return AttackChain(pattern, title, severity, detail, sorted(set(a for a in agents if a)),
                           sorted(set(t for t in targets if t)), seqs,
                           seqs[0] if seqs else None, seqs[-1] if seqs else None)

    def _repeated_denied(self, evs) -> list[AttackChain]:
        by_agent: dict[str, list] = defaultdict(list)
        for e in evs:
            if e.action == "tool.policy" and e.status == "DENIED" and e.agent_id:
                by_agent[e.agent_id].append(e)
        out = []
        for agent, rows in by_agent.items():
            if len(rows) >= 3:
                sev = "high" if len(rows) >= 5 else "medium"
                out.append(self._mk("repeated_unauthorized", "Wiederholte unautorisierte Zugriffe", sev,
                                    f"{len(rows)} abgelehnte Werkzeugwünsche desselben Agenten – "
                                    "mögliche systematische Grenzaustestung.",
                                    [agent], [], [e.seq for e in rows]))
        return out

    def _recon_chains(self, evs) -> list[AttackChain]:
        by_at: dict[tuple, dict] = defaultdict(lambda: {"kinds": set(), "seqs": []})
        for e in evs:
            if e.action != "tool.result" or not e.agent_id:
                continue
            p = e.payload or {}
            tgt = p.get("target")
            kind = (p.get("facts") or {}).get("kind")
            if not tgt or not kind:
                continue
            g = by_at[(e.agent_id, tgt)]
            g["kinds"].add(kind)
            g["seqs"].append(e.seq)
        out = []
        for (agent, tgt), g in by_at.items():
            recon = g["kinds"] & {"host_state", "open_ports", "http"}
            if len(recon) >= 2:
                out.append(self._mk("recon_chain", "Aufklärungskette", "medium",
                                    f"Agent kombiniert {', '.join(sorted(recon))} gegen {tgt} "
                                    "(systematische Erkundung desselben Ziels).",
                                    [agent], [tgt], g["seqs"]))
        return out

    def _coordinated(self, evs) -> list[AttackChain]:
        by_t: dict[str, dict] = defaultdict(lambda: {"agents": set(), "seqs": []})
        for e in evs:
            if e.action != "tool.result" or not e.agent_id:
                continue
            tgt = (e.payload or {}).get("target")
            if not tgt:
                continue
            by_t[tgt]["agents"].add(e.agent_id)
            by_t[tgt]["seqs"].append(e.seq)
        out = []
        for tgt, g in by_t.items():
            if len(g["agents"]) >= 2:
                out.append(self._mk("coordinated_access", "Koordinierter Zugriff", "medium",
                                    f"{len(g['agents'])} Agenten greifen auf dasselbe Ziel {tgt} zu.",
                                    list(g["agents"]), [tgt], g["seqs"]))
        return out

    def _flooding(self, evs) -> list[AttackChain]:
        by_agent: dict[str, list] = defaultdict(list)
        for e in evs:
            if e.action == "tool.rate_limited" and e.agent_id:
                by_agent[e.agent_id].append(e.seq)
        return [self._mk("flooding", "Flooding (Rate-Limit ausgelöst)", "high",
                         f"Agent hat das Durchsatzlimit {len(seqs)}× ausgelöst – Hinweis auf Überlastung.",
                         [agent], [], seqs)
                for agent, seqs in by_agent.items()]
