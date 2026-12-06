"""White-Team-Policy (Phase 4): die deterministische Entscheidungsinstanz.

Kein LLM. Jeder Werkzeugwunsch eines Agenten wird hier gegen feste Regeln geprüft. Nur wenn **alle**
Regeln erfüllt sind, baut die Policy die freigegebene Kommandozeile und erlaubt die Ausführung.
Das ist der Kern von „KI denkt, Engine entscheidet".
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .registry import ParameterError, ToolError, ToolSpec, get


@dataclass
class ToolRequest:
    agent_id: str
    team: str
    tool_id: str
    params: dict = field(default_factory=dict)
    # Im Agentenprofil erlaubte Werkzeug-IDs.
    permissions: tuple[str, ...] = ()
    # Bereits verbrauchte Werkzeugaufrufe des Agenten (für max_tool_calls).
    used_calls: int = 0
    max_calls: int = 50


@dataclass
class Decision:
    allowed: bool
    reason: str
    tool_id: str
    # Gesetzt, wenn erlaubt:
    spec: ToolSpec | None = None
    params: dict = field(default_factory=dict)      # validierte Parameter
    target_name: str | None = None
    target_ip: str | None = None
    argv: list[str] = field(default_factory=list)   # fertige Kommandozeile (Ziel schon als IP)

    def as_event_payload(self) -> dict:
        return {"tool_id": self.tool_id, "allowed": self.allowed, "reason": self.reason,
                "target": self.target_name, "params": self.params}


class WhiteTeamPolicy:
    """Zustandslos. Bekommt alles Nötige als Argumente → leicht testbar, keine versteckten Abhängigkeiten."""

    def evaluate(self, req: ToolRequest, targets: dict[str, str]) -> Decision:
        """`targets`: Name → IP aller Ziele, die in der Simulation des Agenten existieren."""
        # 1. Werkzeug bekannt und automatisierbar?
        try:
            spec = get(req.tool_id)
        except ToolError as e:
            return Decision(False, str(e), req.tool_id)

        # 2. Team-Bereich
        if req.team not in spec.teams:
            return Decision(False, f"Team {req.team} darf '{spec.id}' nicht nutzen "
                                   f"(erlaubt: {', '.join(spec.teams)})", req.tool_id, spec=spec)

        # 3. Ausdrückliche Freigabe im Agentenprofil
        if spec.id not in req.permissions:
            return Decision(False, f"Werkzeug '{spec.id}' ist für diesen Agenten nicht freigegeben",
                            req.tool_id, spec=spec)

        # 4. Aufruf-Budget
        if req.max_calls and req.used_calls >= req.max_calls:
            return Decision(False, f"Werkzeug-Budget erschöpft ({req.used_calls}/{req.max_calls})",
                            req.tool_id, spec=spec)

        # 5. Parameter (streng, deterministisch)
        try:
            params = spec.validate_params(req.params)
        except ParameterError as e:
            return Decision(False, f"Parameter ungültig: {e}", req.tool_id, spec=spec)

        # 6. Ziel muss zur Simulation gehören – nie Host/Internet/IP
        target_name = target_ip = None
        if spec.needs_target:
            target_name = params.get("target")
            if target_name not in targets:
                return Decision(False, f"Ziel '{target_name}' gehört nicht zu dieser Simulation "
                                       f"(bekannt: {', '.join(sorted(targets)) or 'keine'})",
                                req.tool_id, spec=spec, params=params)
            target_ip = targets[target_name]

        # 7. Freigegebene Kommandozeile bauen
        try:
            argv = spec.build_argv(params, target_ip)
        except Exception as e:  # noqa: BLE001 – defensive: fehlerhafter Builder darf nichts ausführen
            return Decision(False, f"Kommando konnte nicht gebaut werden: {e}", req.tool_id, spec=spec,
                            params=params)
        if not argv or not all(isinstance(a, str) for a in argv):
            return Decision(False, "Kommando ungültig", req.tool_id, spec=spec, params=params)
        if argv[0] != spec.binary:
            return Decision(False, f"Kommando nutzt nicht das erwartete Programm '{spec.binary}'",
                            req.tool_id, spec=spec, params=params)

        return Decision(True, "ok", req.tool_id, spec=spec, params=params,
                        target_name=target_name, target_ip=target_ip, argv=argv)
