"""Werkzeug-Katalog (Phase 4).

Ein Werkzeug ist eine **registrierte Operation** mit festem Parameterschema. Agenten wählen nur
Werkzeug-ID + Parameter; die Control Plane baut daraus das Kommando und führt es in der Sandbox aus.
So kann ein Agent nie ein beliebiges Kommando absetzen – nur die hier definierten, geprüften Aufrufe.

Grundsätze:
- Jedes Werkzeug nennt Team-Bereich, Kategorie, Zone, nötige Capabilities und ein Zeitlimit.
- `build_argv` erhält ausschließlich validierte Parameter und gibt die Kommandozeile als Liste zurück.
- Ziele (`target`) sind **Namen aus der laufenden Simulation**, nie Hosts/IPs. Die Engine löst sie auf
  und lehnt alles ab, was nicht zur Simulation gehört (siehe policy.py / executor.py).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

# Capabilities, die ein Werkzeug höchstens anfordern darf. Mehr lässt das Härtungsprofil nie zu.
from ..sandbox.hardening import CAP_WHITELIST


class ToolError(Exception):
    pass


class ParameterError(ToolError):
    pass


# ------------------------------------------------------------------ Parameter
@dataclass(frozen=True)
class Param:
    """Ein Parameter eines Werkzeugs. Die Prüfung ist bewusst streng und deterministisch."""
    name: str
    kind: str                       # "target" | "int" | "enum" | "str" | "bool"
    required: bool = True
    default: object = None
    # int
    min: int | None = None
    max: int | None = None
    # enum
    choices: tuple[str, ...] = ()
    # str
    pattern: str | None = None
    max_len: int = 200
    help: str = ""

    def validate(self, value) -> object:
        if value is None:
            if self.required:
                raise ParameterError(f"Parameter '{self.name}' fehlt")
            return self.default
        if self.kind in ("target", "str"):
            if not isinstance(value, str):
                raise ParameterError(f"'{self.name}' muss Text sein")
            if len(value) > self.max_len:
                raise ParameterError(f"'{self.name}' zu lang (max {self.max_len})")
            pat = self.pattern or (TARGET_PATTERN if self.kind == "target" else None)
            if pat and not re.fullmatch(pat, value):
                raise ParameterError(f"'{self.name}' hat ein ungültiges Format")
            return value
        if self.kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ParameterError(f"'{self.name}' muss eine ganze Zahl sein")
            if self.min is not None and value < self.min:
                raise ParameterError(f"'{self.name}' < {self.min}")
            if self.max is not None and value > self.max:
                raise ParameterError(f"'{self.name}' > {self.max}")
            return value
        if self.kind == "enum":
            if value not in self.choices:
                raise ParameterError(f"'{self.name}' muss eines von {list(self.choices)} sein")
            return value
        if self.kind == "bool":
            if not isinstance(value, bool):
                raise ParameterError(f"'{self.name}' muss true/false sein")
            return value
        raise ParameterError(f"Unbekannte Parameterart '{self.kind}'")


# Simulationsziele: kleine Namen wie "web01", "db-1". Keine IPs, keine Punkte, kein Slash.
TARGET_PATTERN = r"[a-z0-9][a-z0-9-]{1,40}"
# Portliste wie "22,80,443" oder "1-1024". Wird zusätzlich semantisch geprüft.
PORTSPEC_PATTERN = r"[0-9]{1,5}(?:-[0-9]{1,5})?(?:,[0-9]{1,5}(?:-[0-9]{1,5})?){0,63}"


def _ports_ok(spec: str) -> bool:
    for part in spec.split(","):
        a, _, b = part.partition("-")
        lo = int(a)
        hi = int(b) if b else lo
        if not (0 < lo <= hi <= 65535):
            return False
    return True


# ------------------------------------------------------------------ Werkzeug
@dataclass(frozen=True)
class ToolSpec:
    id: str
    name: str
    category: str                   # "recon" | "analysis" | "defense"
    teams: tuple[str, ...]          # ("RED",) | ("BLUE",) | ("RED","BLUE")
    zone: str                       # "C" (Simulation). Andere Zonen sind Werkzeugen nicht erlaubt.
    binary: str
    build_argv: Callable[[dict, str | None], list[str]]
    params: tuple[Param, ...] = ()
    cap_add: tuple[str, ...] = ()
    timeout_s: int = 120
    description: str = ""
    # true: Werkzeug braucht ein Ziel aus der Simulation (Parameter "target").
    needs_target: bool = True
    # true: läuft NICHT im Agenten-Container, sondern über einen eigenen Blue-Sensor am Sim-Netz.
    sensor: bool = False

    def __post_init__(self):
        bad = set(self.cap_add) - CAP_WHITELIST
        if bad:
            raise ValueError(f"{self.id}: Capabilities nicht erlaubt: {sorted(bad)}")
        if self.zone != "C":
            raise ValueError(f"{self.id}: Werkzeuge laufen nur in Zone C")
        if self.needs_target and not any(p.kind == "target" for p in self.params):
            raise ValueError(f"{self.id}: needs_target, aber kein target-Parameter")

    def validate_params(self, raw: dict) -> dict:
        known = {p.name for p in self.params}
        extra = set(raw) - known
        if extra:
            raise ParameterError(f"Unbekannte Parameter: {sorted(extra)}")
        out = {}
        for p in self.params:
            out[p.name] = p.validate(raw.get(p.name))
            if p.kind == "str" and p.name == "ports" and out[p.name] and not _ports_ok(out[p.name]):
                raise ParameterError("Portangabe außerhalb 1–65535 oder falsch sortiert")
        return out

    def summary(self) -> dict:
        return {
            "id": self.id, "name": self.name, "category": self.category, "teams": list(self.teams),
            "zone": self.zone, "binary": self.binary, "cap_add": list(self.cap_add),
            "timeout_s": self.timeout_s, "needs_target": self.needs_target, "description": self.description,
            "params": [{"name": p.name, "kind": p.kind, "required": p.required, "default": p.default,
                        "choices": list(p.choices), "min": p.min, "max": p.max, "help": p.help}
                       for p in self.params],
        }


# ------------------------------------------------------------------ Katalog
# Zielplatzhalter {target} wird vom Executor durch die simulationsinterne IP ersetzt.
def _argv_tcp_scan(p: dict, target_ip: str | None) -> list[str]:
    # Verbindungs-Scan (-sT): kein Rohsocket nötig, funktioniert ohne NET_RAW als Nicht-root.
    argv = ["nmap", "-sT", "-Pn", "-n", "--open", "-T3", "-p", p["ports"], target_ip]
    if p.get("service"):
        argv.insert(2, "-sV")
    return argv


def _argv_ping(p: dict, target_ip: str | None) -> list[str]:
    return ["nmap", "-sn", "-n", "-PS22,80,443", target_ip]


def _argv_http_head(p: dict, target_ip: str | None) -> list[str]:
    url = f"http://{target_ip}:{p['port']}{p['path']}"
    return ["curl", "-sS", "-m", "10", "-i", "-o", "-", "--max-filesize", "1048576", url]


def _argv_banner(p: dict, target_ip: str | None) -> list[str]:
    # Liest einen Dienst-Banner über eine einzelne TCP-Verbindung (read-only Erkundung).
    return ["nmap", "-sT", "-Pn", "-n", "--script", "banner", "-p", str(p["port"]), target_ip]


def _argv_listen_check(p: dict, target_ip: str | None) -> list[str]:
    # Blue-Team: prüft, welche TCP-Ports auf einem eigenen Dienst offen sind (Bestandsaufnahme).
    return ["nmap", "-sT", "-Pn", "-n", "--open", "-p", p["ports"], target_ip]


def _argv_sensor(p: dict, target_ip: str | None) -> list[str]:
    # Nur zur Anzeige: Der Sensor läuft als eigener Container (dumpcap), nicht im Agenten-Container.
    return ["dumpcap", "-i", "eth0", "-w", "/work/cap.pcap"]


_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        id="recon.host_discovery", name="Host-Erkennung", category="recon", teams=("RED", "BLUE"),
        zone="C", binary="nmap", build_argv=_argv_ping,
        params=(Param("target", "target", help="Simulationsziel"),),
        timeout_s=60,
        description="Prüft per TCP-Ping, ob ein Simulationsziel erreichbar ist.",
    ),
    ToolSpec(
        id="recon.port_scan", name="Port-Scan (TCP connect)", category="recon", teams=("RED", "BLUE"),
        zone="C", binary="nmap", build_argv=_argv_tcp_scan,
        params=(
            Param("target", "target", help="Simulationsziel"),
            Param("ports", "str", required=False, default="1-1024", pattern=PORTSPEC_PATTERN,
                  help="z. B. 22,80,443 oder 1-1024"),
            Param("service", "bool", required=False, default=False, help="Dienst-/Versionskennung"),
        ),
        timeout_s=300,
        description="Verbindungs-Scan offener TCP-Ports eines Simulationsziels. Ohne Rohsockets.",
    ),
    ToolSpec(
        id="recon.banner", name="Banner lesen", category="recon", teams=("RED", "BLUE"),
        zone="C", binary="nmap", build_argv=_argv_banner,
        params=(Param("target", "target"), Param("port", "int", min=1, max=65535)),
        timeout_s=60,
        description="Liest den Begrüßungs-Banner eines einzelnen Dienstes (read-only).",
    ),
    ToolSpec(
        id="recon.http_head", name="HTTP-Kopf abrufen", category="recon", teams=("RED", "BLUE"),
        zone="C", binary="curl", build_argv=_argv_http_head,
        params=(
            Param("target", "target"),
            Param("port", "int", required=False, default=80, min=1, max=65535),
            Param("path", "str", required=False, default="/", pattern=r"/[A-Za-z0-9._~!$&'()*+,;=:@%/-]{0,200}"),
        ),
        timeout_s=30,
        description="Ruft Kopfzeilen + Anfang einer HTTP-Antwort ab (max. 1 MB).",
    ),
    ToolSpec(
        id="defense.port_inventory", name="Port-Bestandsaufnahme", category="defense", teams=("BLUE",),
        zone="C", binary="nmap", build_argv=_argv_listen_check,
        params=(
            Param("target", "target", help="eigener Dienst in der Simulation"),
            Param("ports", "str", required=False, default="1-1024", pattern=PORTSPEC_PATTERN),
        ),
        timeout_s=180,
        description="Blue Team: erfasst offene Ports eines eigenen Dienstes (Soll/Ist-Abgleich).",
    ),
    ToolSpec(
        id="defense.traffic_capture", name="Netzsensor (Mitschnitt)", category="defense", teams=("BLUE",),
        zone="C", binary="dumpcap", build_argv=_argv_sensor,
        params=(), needs_target=False, sensor=True, timeout_s=60,
        description="Blue Team: eigener Sensor-Container am Sim-Netz schneidet im Hintergrund mit; "
                    "liefert die Zahl beobachteter Gegenstellen (Gespräche).",
    ),
)

TOOLS: dict[str, ToolSpec] = {s.id: s for s in _SPECS}
# Werkzeuge, die zwar geplant/bekannt, aber bewusst nicht automatisierbar sind (ehrlich gekennzeichnet).
NON_AUTOMATABLE: dict[str, dict] = {
    "burpsuite.community": {
        "teams": [], "category": "recon", "binary": "burpsuite",
        "reason": "Burp Suite Community hat keine Automatisierungs-API – nur manuell nutzbar."},
}


def get(tool_id: str) -> ToolSpec:
    try:
        return TOOLS[tool_id]
    except KeyError:
        if tool_id in NON_AUTOMATABLE:
            raise ToolError(f"{tool_id}: {NON_AUTOMATABLE[tool_id]['reason']}") from None
        raise ToolError(f"Unbekanntes Werkzeug '{tool_id}'") from None


def catalog() -> list[dict]:
    items = [s.summary() for s in _SPECS]
    for tid, info in NON_AUTOMATABLE.items():
        items.append({"id": tid, "name": tid, "category": info["category"], "teams": info["teams"],
                      "zone": "C", "binary": info["binary"], "params": [], "cap_add": [], "timeout_s": 0,
                      "needs_target": True, "available": False, "description": info["reason"]})
    for it in items:
        it.setdefault("available", True)
    return items


def tools_for_team(team: str) -> list[str]:
    return [s.id for s in _SPECS if team in s.teams]
