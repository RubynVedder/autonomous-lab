"""Phase 5 – Szenario-Baukasten: Vorlagen gültig, eigene Szenarien streng geprüft."""
import pytest

from autonomous_lab.simulation import scenarios


def test_builtin_scenarios_valid():
    cat = scenarios.catalog()
    assert {s["id"] for s in cat} >= {"recon-basics", "two-services"}
    for sid in ("recon-basics", "two-services"):
        scenarios.get(sid).validate()  # wirft nicht


def test_unknown_scenario():
    with pytest.raises(scenarios.ScenarioError):
        scenarios.get("gibtsnicht")


def test_from_dict_roundtrip():
    s = scenarios.from_dict({
        "id": "mini", "name": "Mini", "description": "x",
        "targets": [{"name": "web01", "command": ["python3", "-m", "http.server", "8080"]}],
        "objectives": [{"id": "o1", "team": "RED", "kind": "red_open_port",
                        "description": "Port", "params": {"target": "web01", "port": 8080}}],
    })
    assert s.id == "mini" and len(s.service_targets()) == 1


@pytest.mark.parametrize("bad", [
    {"id": "X", "targets": [{"name": "web01", "command": ["x"]}], "objectives": []},            # ID-Format
    {"id": "m", "targets": [], "objectives": []},                                               # kein Ziel
    {"id": "m", "targets": [{"name": "web01", "kind": "service"}], "objectives": []},           # Dienst ohne command
    {"id": "m", "targets": [{"name": "web01", "command": ["x"]}],
     "objectives": [{"id": "o", "team": "RED", "kind": "nope", "params": {"target": "web01"}}]},  # Objective-Art
    {"id": "m", "targets": [{"name": "web01", "command": ["x"]}],
     "objectives": [{"id": "o", "team": "RED", "kind": "red_open_port", "params": {"target": "ghost"}}]},  # Ziel fehlt
])
def test_from_dict_rejects_bad(bad):
    with pytest.raises(scenarios.ScenarioError):
        scenarios.from_dict(bad)


def test_abstract_target_allowed():
    s = scenarios.from_dict({
        "id": "abs", "targets": [
            {"name": "web01", "command": ["python3", "-m", "http.server", "8080"]},
            {"name": "winsrv", "kind": "abstract", "note": "Windows-Server (nur Zustand)"}],
        "objectives": [{"id": "o1", "team": "RED", "kind": "red_open_port",
                        "params": {"target": "web01", "port": 8080}}],
    })
    assert [t.name for t in s.targets if t.kind == "abstract"] == ["winsrv"]
