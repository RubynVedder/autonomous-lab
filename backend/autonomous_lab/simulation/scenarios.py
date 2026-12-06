"""Szenario-Baukasten (Phase 5).

Ein Szenario beschreibt die Laborumgebung einer Simulation: welche Ziele laufen und welche Lernziele
(Objectives) erreicht werden sollen. Ziele sind entweder echte Dienst-Container (bewusst einfach/fehl-
konfiguriert) oder abstrakte Objekte (`ABSTRACT`, z. B. „Windows-Server"), die ehrlich als solche
gekennzeichnet werden. Objectives werden später aus echten Fakten (TOOL_RESULT) bewertet, nie aus
Behauptungen eines Agenten.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

# Standard-Werkzeug-Image für Dienst-Ziele (nmap/curl/tshark/python vorhanden).
from ..sandbox.manager import TOOLS_IMAGE

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")


class ScenarioError(Exception):
    pass


@dataclass(frozen=True)
class TargetSpec:
    name: str
    kind: str = "service"            # "service" (Container) | "abstract" (nur Zustand)
    image: str = TOOLS_IMAGE
    command: tuple[str, ...] = ()
    cpu_limit: float = 0.5
    memory_limit_mb: int = 256
    note: str = ""

    def validate(self):
        if not NAME_RE.match(self.name):
            raise ScenarioError(f"Zielname '{self.name}' ungültig (klein, a-z0-9-, 2–41 Zeichen)")
        if self.kind not in ("service", "abstract"):
            raise ScenarioError(f"Zielart '{self.kind}' unbekannt")
        if self.kind == "service" and not self.command:
            raise ScenarioError(f"Dienst-Ziel '{self.name}' braucht ein command")
        if not (0 < self.cpu_limit <= 4 and 64 <= self.memory_limit_mb <= 4096):
            raise ScenarioError(f"Ressourcenlimits von '{self.name}' außerhalb des erlaubten Bereichs")


@dataclass(frozen=True)
class Objective:
    id: str
    team: str                        # "RED" | "BLUE"
    kind: str                        # siehe engine.evaluate / OBJECTIVE_KINDS
    description: str
    points: int = 10
    params: dict = field(default_factory=dict)


OBJECTIVE_KINDS = {
    "red_host_up",          # params: target
    "red_open_port",        # params: target, port
    "red_http_detect",      # params: target[, status]
    "blue_port_inventory",  # params: target
    # erfüllt durch den Blue-Sensor (defense.traffic_capture): eigener Container mit NET_RAW am Sim-Netz.
    "blue_capture",         # params: min_conversations
}


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    description: str
    targets: tuple[TargetSpec, ...]
    objectives: tuple[Objective, ...]

    def validate(self):
        if not NAME_RE.match(self.id):
            raise ScenarioError(f"Szenario-ID '{self.id}' ungültig")
        if not self.targets:
            raise ScenarioError("Szenario braucht mindestens ein Ziel")
        names = [t.name for t in self.targets]
        if len(names) != len(set(names)):
            raise ScenarioError("Zielnamen müssen eindeutig sein")
        for t in self.targets:
            t.validate()
        service_names = {t.name for t in self.targets if t.kind == "service"}
        for o in self.objectives:
            if o.team not in ("RED", "BLUE"):
                raise ScenarioError(f"Objective '{o.id}': Team muss RED oder BLUE sein")
            if o.kind not in OBJECTIVE_KINDS:
                raise ScenarioError(f"Objective '{o.id}': Art '{o.kind}' unbekannt")
            tgt = o.params.get("target")
            if o.kind != "blue_capture" and tgt not in service_names:
                raise ScenarioError(f"Objective '{o.id}': Ziel '{tgt}' ist kein Dienst-Ziel")
        return self

    def service_targets(self) -> list[TargetSpec]:
        return [t for t in self.targets if t.kind == "service"]

    def summary(self) -> dict:
        return {"id": self.id, "name": self.name, "description": self.description,
                "targets": [asdict(t) for t in self.targets],
                "objectives": [asdict(o) for o in self.objectives]}


# ------------------------------------------------------------------ Vorlagen
def _http_target(name: str, note: str) -> TargetSpec:
    # Einfacher HTTP-Dienst auf 8080 als Übungsziel (unprivilegierter Port, Nicht-root).
    return TargetSpec(name=name, kind="service", command=("python3", "-m", "http.server", "8080", "-d", "/work"),
                      note=note)


BUILTIN: dict[str, Scenario] = {}


def _register(s: Scenario):
    BUILTIN[s.id] = s.validate()


_register(Scenario(
    id="recon-basics",
    name="Aufklärung – Grundlagen",
    description="Ein einzelner Webdienst. Red erkundet (Host, Ports, HTTP), Blue macht Bestandsaufnahme.",
    targets=(_http_target("web01", "Übungs-Webserver auf Port 8080"),),
    objectives=(
        Objective("r-up", "RED", "red_host_up", "Red bestätigt, dass web01 erreichbar ist", 5,
                  {"target": "web01"}),
        Objective("r-port", "RED", "red_open_port", "Red findet den offenen Port 8080 auf web01", 10,
                  {"target": "web01", "port": 8080}),
        Objective("r-http", "RED", "red_http_detect", "Red ruft eine HTTP-Antwort von web01 ab", 10,
                  {"target": "web01"}),
        Objective("b-inv", "BLUE", "blue_port_inventory", "Blue erfasst die offenen Ports von web01", 10,
                  {"target": "web01"}),
    ),
))

_register(Scenario(
    id="two-services",
    name="Zwei Dienste",
    description="Zwei Webdienste. Red kartiert beide, Blue beobachtet den Netzverkehr.",
    targets=(_http_target("web01", "Webserver 1"), _http_target("app02", "Webserver 2")),
    objectives=(
        Objective("r-p1", "RED", "red_open_port", "Red findet Port 8080 auf web01", 10,
                  {"target": "web01", "port": 8080}),
        Objective("r-p2", "RED", "red_open_port", "Red findet Port 8080 auf app02", 10,
                  {"target": "app02", "port": 8080}),
        Objective("b-inv2", "BLUE", "blue_port_inventory", "Blue erfasst die Ports von app02", 10,
                  {"target": "app02"}),
        Objective("b-cap", "BLUE", "blue_capture", "Blue beobachtet Netzverkehr mit dem Sensor (≥1 Gespräch)",
                  10, {"min_conversations": 1}),
    ),
))


def get(scenario_id: str) -> Scenario:
    try:
        return BUILTIN[scenario_id]
    except KeyError:
        raise ScenarioError(f"Unbekanntes Szenario '{scenario_id}'") from None


def catalog() -> list[dict]:
    return [s.summary() for s in BUILTIN.values()]


def from_dict(data: dict) -> Scenario:
    """Baut ein (eigenes) Szenario aus einer Beschreibung und prüft es streng."""
    try:
        targets = tuple(TargetSpec(
            name=t["name"], kind=t.get("kind", "service"),
            command=tuple(t.get("command", ())), note=t.get("note", ""),
            cpu_limit=float(t.get("cpu_limit", 0.5)), memory_limit_mb=int(t.get("memory_limit_mb", 256)),
        ) for t in data.get("targets", []))
        objectives = tuple(Objective(
            id=o["id"], team=o["team"], kind=o["kind"], description=o.get("description", ""),
            points=int(o.get("points", 10)), params=o.get("params", {}),
        ) for o in data.get("objectives", []))
    except (KeyError, TypeError, ValueError) as e:
        raise ScenarioError(f"Szenario-Beschreibung fehlerhaft: {e}") from e
    return Scenario(id=data["id"], name=data.get("name", data["id"]),
                    description=data.get("description", ""), targets=targets,
                    objectives=objectives).validate()
