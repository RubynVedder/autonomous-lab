"""Phase 4 – Werkzeug-Katalog, White-Team-Policy, Auswertung (ohne Docker/Netz)."""
from dataclasses import dataclass

import pytest

from autonomous_lab.tools import findings, registry
from autonomous_lab.tools.policy import ToolRequest, WhiteTeamPolicy


# ---------------- Registry / Parameter ----------------
def test_catalog_shapes():
    cat = registry.catalog()
    ids = {t["id"] for t in cat}
    assert "recon.port_scan" in ids and "defense.port_inventory" in ids
    burp = next(t for t in cat if t["id"] == "burpsuite.community")
    assert burp["available"] is False  # ehrlich als nicht automatisierbar geführt
    # Netz-Mitschnitt ist jetzt über einen eigenen Blue-Sensor automatisierbar (Team BLUE, kein Ziel).
    cap = next(t for t in cat if t["id"] == "defense.traffic_capture")
    assert cap["available"] is True and cap["teams"] == ["BLUE"] and cap["needs_target"] is False


def test_port_scan_argv_uses_connect_scan():
    spec = registry.get("recon.port_scan")
    p = spec.validate_params({"target": "web01", "ports": "22,80,443", "service": True})
    argv = spec.build_argv(p, "10.0.0.5")
    assert argv[0] == "nmap" and "-sT" in argv and "-sV" in argv and argv[-1] == "10.0.0.5"
    assert "22,80,443" in argv


@pytest.mark.parametrize("ports", ["0", "70000", "80-20", "22;rm", "1-2-3"])
def test_bad_portspec_rejected(ports):
    spec = registry.get("recon.port_scan")
    with pytest.raises(registry.ParameterError):
        spec.validate_params({"target": "web01", "ports": ports})


@pytest.mark.parametrize("target", ["1.2.3.4", "../x", "web 01", "WEB", "a" * 60])
def test_bad_target_rejected(target):
    spec = registry.get("recon.port_scan")
    with pytest.raises(registry.ParameterError):
        spec.validate_params({"target": target})


def test_unknown_param_rejected():
    spec = registry.get("recon.host_discovery")
    with pytest.raises(registry.ParameterError):
        spec.validate_params({"target": "web01", "evil": "x"})


def test_http_path_pattern():
    spec = registry.get("recon.http_head")
    with pytest.raises(registry.ParameterError):
        spec.validate_params({"target": "web01", "path": "/../etc/passwd\n"})
    ok = spec.validate_params({"target": "web01", "path": "/health"})
    assert ok["path"] == "/health"


# ---------------- Policy ----------------
@dataclass
class FakeAgent:
    id: str = "a1"
    team: str = "RED"
    tool_permissions: tuple = ("recon.port_scan", "recon.host_discovery")
    max_tool_calls: int = 50


def _req(agent: FakeAgent, tool_id, params, used=0):
    return ToolRequest(agent.id, agent.team, tool_id, params, tuple(agent.tool_permissions),
                       used, agent.max_tool_calls)


def test_policy_allows_permitted_tool_on_sim_target():
    pol = WhiteTeamPolicy()
    d = pol.evaluate(_req(FakeAgent(), "recon.port_scan", {"target": "web01", "ports": "80"}),
                     {"web01": "10.0.0.9"})
    assert d.allowed and d.target_ip == "10.0.0.9" and "10.0.0.9" in d.argv


def test_policy_blocks_target_outside_simulation():
    pol = WhiteTeamPolicy()
    d = pol.evaluate(_req(FakeAgent(), "recon.port_scan", {"target": "web01"}), {"db01": "10.0.0.2"})
    assert not d.allowed and "gehört nicht zu dieser Simulation" in d.reason


def test_policy_blocks_tool_not_permitted():
    pol = WhiteTeamPolicy()
    d = pol.evaluate(_req(FakeAgent(), "recon.banner", {"target": "web01", "port": 22}),
                     {"web01": "10.0.0.9"})
    assert not d.allowed and "nicht freigegeben" in d.reason


def test_policy_blocks_wrong_team():
    # defense.* ist nur Blue; ein Red-Agent darf es nicht, selbst mit Freigabe.
    red = FakeAgent(team="RED", tool_permissions=("defense.port_inventory",))
    d = WhiteTeamPolicy().evaluate(_req(red, "defense.port_inventory", {"target": "web01"}),
                                   {"web01": "10.0.0.9"})
    assert not d.allowed and "darf" in d.reason


def test_policy_enforces_call_budget():
    pol = WhiteTeamPolicy()
    d = pol.evaluate(_req(FakeAgent(max_tool_calls=3), "recon.port_scan", {"target": "web01"}, used=3),
                     {"web01": "10.0.0.9"})
    assert not d.allowed and "Budget" in d.reason


def test_policy_unknown_tool():
    d = WhiteTeamPolicy().evaluate(_req(FakeAgent(), "nope.zap", {}), {})
    assert not d.allowed and "Unbekannt" in d.reason


# ---------------- Findings ----------------
def test_findings_open_ports():
    out = "PORT   STATE SERVICE VERSION\n22/tcp open  ssh OpenSSH 9\n80/tcp open  http nginx\n"
    f = findings.parse("recon.port_scan", out)
    assert f["kind"] == "open_ports" and f["count"] == 2
    assert {p["port"] for p in f["open_ports"]} == {22, 80}


def test_findings_http_status():
    f = findings.parse("recon.http_head", "HTTP/1.1 200 OK\r\nServer: nginx/1.25\r\n\r\n")
    assert f["status"] == 200 and "nginx" in f["server"]


def test_findings_none_for_garbage():
    assert findings.parse("recon.port_scan", "kein nmap output")["count"] == 0


# ---------------- Modell-Stärken (Einschätzung) ----------------
def test_model_strengths():
    from autonomous_lab.model_hints import model_strengths
    assert "Code" in model_strengths("qwen2.5-coder:14b", "qwen2", 9_000_000_000)
    assert "Reasoning" in model_strengths("deepseek-r1:14b", "qwen2", 9_000_000_000)
    assert "Tool-Calling" in model_strengths("qwen3:8b", "qwen3", 5_200_000_000)
    assert "Schnell" in model_strengths("qwen3:8b", "qwen3", 5_200_000_000)
    assert "Stark" in model_strengths("deepseek-r1:32b", "qwen2", 19_900_000_000)
    assert model_strengths("irgendwas:1b", None, 1_000_000_000)  # nie leer
