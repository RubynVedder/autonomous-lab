import pytest
from fastapi.testclient import TestClient

from autonomous_lab.api import create_app
from autonomous_lab.config import Settings


class FakeFirewall:
    def status(self):
        from autonomous_lab.sandbox.firewall import FirewallStatus
        return FirewallStatus(True, True, True, True, True, False)


class FakeSandbox:
    """Ersetzt Docker/Firewall in Unit-Tests. Preflight-Ergebnis steuerbar."""

    def __init__(self, events):
        self.events = events
        self.firewall = FakeFirewall()
        self.preflight_ok = True
        self.calls = []

    def emergency_stop(self):
        self.calls.append("emergency_stop")
        return {"firewall_lockdown": True, "killed": ["al-sim-x-red"], "networks_cleared": [], "errors": []}

    def release_lockdown(self):
        self.calls.append("release_lockdown")
        return {"ok": True}

    def preflight_simulation(self):
        from autonomous_lab.sandbox.manager import SecurityReport
        self.calls.append("preflight")
        r = SecurityReport(zone="C", firewall={"ok": True})
        if not self.preflight_ok:
            r.extra.append({"check": "host 172.20.0.1:11434", "pass": False, "detail": "open"})
        r.ok = not r.failures()
        return r

    def start_simulation_sandbox(self, sim_id, agents):
        from autonomous_lab.sandbox.manager import PreflightFailed
        r = self.preflight_simulation()
        if not r.ok:
            raise PreflightFailed(r)
        return {"network": f"al-sim-{sim_id}", "containers": [a.name for a in agents]}

    def start_simulation_env(self, sim_id, agents, targets):
        from autonomous_lab.sandbox.manager import PreflightFailed
        r = self.preflight_simulation()
        if not r.ok:
            raise PreflightFailed(r)
        return {"network": f"al-sim-{sim_id}", "bridge": "br",
                "targets": {t.name: f"10.0.0.{i + 10}" for i, t in enumerate(targets)},
                "agents": {a.id: f"{sim_id}-{a.name}" for a in agents}}

    def teardown_simulation(self, sim_id):
        self.calls.append(f"teardown:{sim_id}")
        return {"removed": []}

    def exec_tool(self, container, argv, *, timeout_s, workdir="/work"):
        # Gibt je nach Werkzeug eine passende Beispielausgabe zurück.
        self.calls.append(f"exec:{argv[0]}")
        if "-sn" in argv:
            out = "Host is up (0.001s latency).\n"
        else:
            out = "PORT     STATE SERVICE\n8080/tcp open  http-proxy\n"
        return {"exit_code": 0, "stdout": out, "stderr": "", "timed_out": False, "duration_s": 0.2}


@pytest.fixture
def make_client(sqlite_url, ollama_client, tmp_path):
    holder = {}

    def factory(events):
        holder["sb"] = FakeSandbox(events)
        return holder["sb"]

    def make():
        s = Settings(database_url=sqlite_url, redis_url="redis://127.0.0.1:1/0", data_dir=tmp_path / "data")
        return TestClient(create_app(s, ollama_client, sandbox_factory=factory)), holder
    return make


@pytest.fixture
def client(make_client):
    c, _ = make_client()
    with c:
        yield c


AGENT = {"name": "blue-soc-01", "team": "BLUE", "role": "BLUE_SOC_ANALYST", "model": "small:latest"}


def test_health(client):
    h = client.get("/api/health").json()
    assert h["database"]["ok"] and h["ollama"]["version"] == "fake-1.0"
    assert h["redis"]["ok"] is False  # absichtlich falscher Port → ehrlich gemeldet
    assert h["scheduler"]["workers_alive"] == 1


def test_features_marks_unimplemented(client):
    f = client.get("/api/features").json()
    assert f["sandbox_manager"]["status"] == "available"
    assert f["kali_tools"]["status"] == "available" and f["gvisor_runtime"]["status"] == "available"
    assert f["simulation_engine"]["status"] == "available" and f["red_vs_blue"]["status"] == "available"
    assert f["performance_engine"]["status"] == "available"
    assert f["custom_apparmor"]["status"] == "available"
    # Alle Module sind jetzt implementiert; keines mehr als not_implemented geführt.
    assert all(v["status"] != "not_implemented" for v in f.values())


def test_agent_crud(client):
    r = client.post("/api/agents", json=AGENT)
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert client.post("/api/agents", json=AGENT).status_code == 409
    assert client.get(f"/api/agents/{aid}").json()["role"] == "BLUE_SOC_ANALYST"
    assert len(client.get("/api/agents", params={"team": "BLUE"}).json()) == 1
    assert client.get("/api/agents", params={"team": "RED"}).json() == []
    r = client.post(f"/api/agents/{aid}/status", json={"status": "EXECUTING"})
    assert r.status_code == 409
    assert client.post(f"/api/agents/{aid}/status", json={"status": "INITIALIZING"}).status_code == 200
    assert client.delete(f"/api/agents/{aid}").status_code == 409
    client.post(f"/api/agents/{aid}/status", json={"status": "IDLE"})
    assert client.delete(f"/api/agents/{aid}").status_code == 204
    assert client.get(f"/api/agents/{aid}").status_code == 404


def test_agent_validation(client):
    assert client.post("/api/agents", json={**AGENT, "role": "RED_OPERATOR"}).status_code == 422
    r = client.post("/api/agents", json={**AGENT, "model": "nope:1b"})
    assert r.status_code == 422 and "nicht vorhanden" in r.text
    r = client.post("/api/agents", json={**AGENT, "model": "big:latest"})
    assert r.status_code == 422 and "GPU-Budget" in r.text


def test_models_endpoints(client):
    ms = {m["name"]: m for m in client.get("/api/models").json()}
    assert ms["small:latest"]["fits_gpu_budget"] and not ms["big:latest"]["fits_gpu_budget"]
    r = client.post("/api/models/chat", json={"model": "small:latest",
                                              "messages": [{"role": "user", "content": "x"}]})
    assert r.json()["content"] == "echo:x"
    st = client.get("/api/models/stats").json()
    assert st[0]["calls"] == 1 and st[0]["ok"] == 1 and st[0]["prompt_tokens"] == 7


def test_emergency_stop_and_reset(make_client):
    msg = {"model": "small:latest", "messages": [{"role": "user", "content": "x"}]}
    c, h = make_client()
    with c:
        r = c.post("/api/emergency-stop").json()
        assert r["state"] == "EMERGENCY_STOP" and r["sandbox"]["firewall_lockdown"] and r["anchor"]["seq"] > 0
        assert c.post("/api/models/chat", json=msg).status_code == 423
        assert c.get("/api/health").json()["ok"] is False
        # Preflight schlägt fehl → kein Neustart, Lab wird wieder dicht gemacht
        h["sb"].preflight_ok = False
        r = c.post("/api/emergency-stop/reset")
        assert r.status_code == 409 and "Sicherheitsprüfung" in r.text
        assert h["sb"].calls[-3:] == ["release_lockdown", "preflight", "emergency_stop"]
        assert c.post("/api/models/chat", json=msg).status_code == 423
        # Simulation-Start während Not-Aus verboten
        assert c.post("/api/sandbox/simulations/sim-0001/start", json={"agent_ids": ["x"]}).status_code == 423
    # Neustart der Control Plane: Not-Aus bleibt aktiv
    c, h = make_client()
    with c:
        assert c.get("/api/health").json()["emergency_stop"]["active"] is True
        assert c.post("/api/models/chat", json=msg).status_code == 423
        h["sb"].preflight_ok = True
        r = c.post("/api/emergency-stop/reset")
        assert r.status_code == 200 and r.json()["event_chain"]["ok"] and r.json()["anchors"]["ok"]
        assert c.post("/api/models/chat", json=msg).status_code == 200
        assert c.post("/api/emergency-stop/reset").status_code == 409


def test_simulation_start_gated_by_preflight(make_client):
    c, h = make_client()
    with c:
        aid = c.post("/api/agents", json=AGENT).json()["id"]
        h["sb"].preflight_ok = False
        r = c.post("/api/sandbox/simulations/sim-0001/start", json={"agent_ids": [aid]})
        assert r.status_code == 412 and "11434" in r.text
        h["sb"].preflight_ok = True
        r = c.post("/api/sandbox/simulations/sim-0001/start", json={"agent_ids": [aid]})
        assert r.status_code == 200 and r.json()["containers"] == ["blue-soc-01"]
        assert c.post("/api/sandbox/simulations/sim-0001/start", json={"agent_ids": ["nope"]}).status_code == 404
        for bad in ("../x", "A", "a b", "-abc"):
            assert c.post(f"/api/sandbox/simulations/{bad}/start",
                          json={"agent_ids": [aid]}).status_code in (404, 405, 422)


def test_anchor_detects_rewritten_chain(make_client, engine):
    """Superuser schreibt Ereignisse inkl. Hashes neu → Anker in der Datei widerspricht."""
    from sqlalchemy import text
    c, _ = make_client()
    with c:
        c.post("/api/emergency-stop")  # schreibt Anker
        assert c.get("/api/events/verify").json()["anchors"]["ok"]
        with engine.begin() as conn:
            conn.execute(text("DROP TRIGGER al_events_no_update"))
            conn.execute(text("UPDATE events SET hash='f'||substr(hash,2)"))
        v = c.get("/api/events/verify").json()
        assert not v["anchors"]["ok"]
        assert c.post("/api/emergency-stop/reset").status_code == 409


def test_events_and_verify(client):
    client.post("/api/agents", json=AGENT)
    evs = client.get("/api/events").json()
    assert [e["action"] for e in evs][:2] == ["control_plane.started", "agent.created"]
    assert client.get("/api/events/verify").json()["ok"]
    assert client.get("/api/events", params={"type": "BOGUS"}).status_code == 422


def test_resources(client):
    r = client.get("/api/system/resources").json()
    assert r["cpu_count"] > 0 and 0 <= r["memory"]["used_percent"] <= 100


def test_frontend_served(client):
    from autonomous_lab.config import ROOT
    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        pytest.skip("Frontend nicht gebaut")
    r = client.get("/")
    assert r.status_code == 200 and "AUTONOMOUS LAB" in r.text
    assert client.get("/api/health").status_code == 200  # API hat Vorrang vor statischen Dateien


# ---------------- Phase 4: Werkzeuge & Repositories ----------------
RED_AGENT = {"name": "red-op-01", "team": "RED", "role": "RED_OPERATOR", "model": "small:latest",
             "tool_permissions": ["recon.port_scan", "recon.host_discovery"]}


def test_tools_catalog(client):
    cat = client.get("/api/tools").json()
    assert any(t["id"] == "recon.port_scan" for t in cat)
    red = client.get("/api/tools", params={"team": "RED"}).json()
    assert all("RED" in t["teams"] for t in red if t["teams"])


def test_tool_preview_allow_and_deny(client):
    aid = client.post("/api/agents", json=RED_AGENT).json()["id"]
    ok = client.post("/api/tools/preview", json={
        "agent_id": aid, "tool_id": "recon.port_scan",
        "params": {"target": "web01", "ports": "80"}, "targets": ["web01"]}).json()
    assert ok["allowed"] is True
    deny = client.post("/api/tools/preview", json={
        "agent_id": aid, "tool_id": "recon.port_scan",
        "params": {"target": "web01"}, "targets": ["db01"]}).json()
    assert deny["allowed"] is False and "Simulation" in deny["reason"]
    notperm = client.post("/api/tools/preview", json={
        "agent_id": aid, "tool_id": "recon.banner",
        "params": {"target": "web01", "port": 22}, "targets": ["web01"]}).json()
    assert notperm["allowed"] is False


def test_repo_pipeline_via_api(client):
    r = client.post("/api/repos", json={"url": "https://github.com/nmap/nmap"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert client.post("/api/repos", json={"url": "https://evil.com/x/y"}).status_code == 422
    assert client.post(f"/api/repos/{cid}/fetch").json()["state"] == "FETCHED"
    assert client.post(f"/api/repos/{cid}/scan", json={"verdict": "clean"}).json()["state"] == "SCANNED"
    assert client.post(f"/api/repos/{cid}/approve", json={"reason": "ok"}).json()["state"] == "APPROVED"
    assert client.post(f"/api/repos/{cid}/install").json()["state"] == "INSTALLED"
    # Nach INSTALLED kein weiterer Übergang.
    assert client.post(f"/api/repos/{cid}/reject").status_code == 409
    assert len(client.get("/api/repos").json()) == 1


# ---------------- Phase 5: Szenarien & Simulationen ----------------
def test_scenarios_listed(client):
    cat = client.get("/api/scenarios").json()
    assert {s["id"] for s in cat} >= {"recon-basics", "two-services"}


def test_simulation_flow(client):
    red = client.post("/api/agents", json={**RED_AGENT, "tool_permissions":
                      ["recon.port_scan", "recon.host_discovery"]}).json()["id"]
    blue = client.post("/api/agents", json={**AGENT, "tool_permissions":
                      ["defense.port_inventory"]}).json()["id"]
    # Anlegen
    r = client.post("/api/simulations", json={"scenario_id": "recon-basics",
                    "agent_ids": [red, blue], "name": "T"})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["state"] == "CREATED"
    # Starten (Fake-Sandbox, Preflight ok)
    st = client.post(f"/api/simulations/{sid}/start").json()
    assert st["state"] == "RUNNING" and "web01" in st["targets"]
    # Werkzeuge über die Simulation ausführen → Fakten entstehen
    assert client.post(f"/api/simulations/{sid}/tool", json={
        "agent_id": red, "tool_id": "recon.host_discovery", "params": {"target": "web01"}}).json()["allowed"]
    assert client.post(f"/api/simulations/{sid}/tool", json={
        "agent_id": red, "tool_id": "recon.port_scan",
        "params": {"target": "web01", "ports": "8080"}}).json()["allowed"]
    client.post(f"/api/simulations/{sid}/tool", json={
        "agent_id": blue, "tool_id": "defense.port_inventory", "params": {"target": "web01"}})
    # Bewerten
    ev = client.post(f"/api/simulations/{sid}/evaluate").json()
    met = {o["id"]: o["met"] for o in ev["objectives"]}
    assert met["r-up"] and met["r-port"] and met["b-inv"]
    assert ev["red_score"] >= 15
    # Stoppen
    out = client.post(f"/api/simulations/{sid}/stop").json()
    assert out["state"] == "COMPLETED"


def test_simulation_tool_denied_for_foreign_target(client):
    red = client.post("/api/agents", json={**RED_AGENT, "name": "red-op-9",
                      "tool_permissions": ["recon.port_scan"]}).json()["id"]
    blue = client.post("/api/agents", json={**AGENT, "name": "blue-9",
                      "tool_permissions": ["defense.port_inventory"]}).json()["id"]
    sid = client.post("/api/simulations", json={"scenario_id": "recon-basics",
                      "agent_ids": [red, blue]}).json()["id"]
    client.post(f"/api/simulations/{sid}/start")
    # Ziel, das es im Szenario nicht gibt → Policy lehnt ab.
    out = client.post(f"/api/simulations/{sid}/tool", json={
        "agent_id": red, "tool_id": "recon.port_scan", "params": {"target": "ghost"}}).json()
    assert out["allowed"] is False


def test_simulation_create_needs_both_teams(client):
    red = client.post("/api/agents", json={**RED_AGENT, "name": "red-solo"}).json()["id"]
    r = client.post("/api/simulations", json={"scenario_id": "recon-basics", "agent_ids": [red]})
    assert r.status_code == 422 and "Teams" in r.text


# ---------------- Phase 6: Red vs Blue + Auswertung ----------------
import time as _time  # noqa: E402


def _running_sim(client):
    red = client.post("/api/agents", json={**RED_AGENT, "name": "red-run",
                      "tool_permissions": ["recon.port_scan"]}).json()["id"]
    blue = client.post("/api/agents", json={**AGENT, "name": "blue-run",
                      "tool_permissions": ["defense.port_inventory"]}).json()["id"]
    sid = client.post("/api/simulations", json={"scenario_id": "recon-basics",
                      "agent_ids": [red, blue]}).json()["id"]
    client.post(f"/api/simulations/{sid}/start")
    return sid, red, blue


def test_autorun_background_runs_and_finishes(client):
    sid, _red, _blue = _running_sim(client)
    r = client.post(f"/api/simulations/{sid}/autorun", json={"max_rounds": 2, "max_steps": 4})
    assert r.status_code == 200 and r.json()["started"] is True
    # Zweiter Start, solange er läuft, wird abgelehnt (oder er ist schon fertig → egal).
    for _ in range(100):
        st = client.get(f"/api/simulations/{sid}/autorun").json()
        if not st["running"]:
            break
        _time.sleep(0.05)
    assert st["running"] is False
    # Ein autorun-Abschlussereignis muss vorliegen.
    acts = [e["action"] for e in client.get("/api/events", params={"simulation_id": sid, "limit": 1000}).json()]
    assert "simulation.autorun_started" in acts and "simulation.autorun_finished" in acts


def test_autorun_rejected_when_not_running(client):
    red = client.post("/api/agents", json={**RED_AGENT, "name": "red-nr",
                      "tool_permissions": ["recon.port_scan"]}).json()["id"]
    blue = client.post("/api/agents", json={**AGENT, "name": "blue-nr",
                      "tool_permissions": ["defense.port_inventory"]}).json()["id"]
    sid = client.post("/api/simulations", json={"scenario_id": "recon-basics",
                      "agent_ids": [red, blue]}).json()["id"]
    # noch CREATED
    assert client.post(f"/api/simulations/{sid}/autorun", json={}).status_code == 409


def test_analytics_report_and_overview(client):
    sid, red, _blue = _running_sim(client)
    client.post(f"/api/simulations/{sid}/tool", json={
        "agent_id": red, "tool_id": "recon.port_scan", "params": {"target": "web01", "ports": "8080"}})
    rep = client.get(f"/api/analytics/simulations/{sid}").json()
    assert rep["simulation"]["id"] == sid
    assert any(a["agent_id"] == red for a in rep["agents"])
    assert "winner" in rep["scores"]
    ov = client.get("/api/analytics/overview").json()
    assert ov["simulations"] >= 1 and "by_state" in ov


# ---------------- Verbesserung #1: optionales API-Token + Loopback-Schutz ----------------
def test_api_token_required_when_set(sqlite_url, ollama_client, tmp_path):
    from autonomous_lab.api import create_app
    from autonomous_lab.config import Settings
    s = Settings(database_url=sqlite_url, redis_url="redis://127.0.0.1:1/0",
                 data_dir=tmp_path / "d", api_token="geheim123")
    with TestClient(create_app(s, ollama_client, sandbox_factory=lambda e: FakeSandbox(e))) as c:
        # /health bleibt frei (für die Start-Bereitschaftsprüfung).
        assert c.get("/api/health").status_code == 200
        # Ohne Token: 401.
        assert c.get("/api/agents").status_code == 401
        # Falscher Token: 401.
        assert c.get("/api/agents", headers={"authorization": "Bearer falsch"}).status_code == 401
        # Richtiger Token: ok.
        assert c.get("/api/agents", headers={"authorization": "Bearer geheim123"}).status_code == 200


def test_no_token_still_open(client):
    # Ohne gesetztes Token (Standard) ist alles wie bisher erreichbar.
    assert client.get("/api/agents").status_code == 200


def test_refuses_non_loopback_without_token(sqlite_url, tmp_path):
    from autonomous_lab.api import create_app
    from autonomous_lab.config import Settings
    import pytest as _pt
    s = Settings(database_url=sqlite_url, data_dir=tmp_path / "d", api_host="0.0.0.0", api_token="")
    with _pt.raises(RuntimeError, match="nicht Loopback"):
        create_app(s)
    # Mit Token ist die Nicht-Loopback-Bindung erlaubt.
    s2 = Settings(database_url=sqlite_url, data_dir=tmp_path / "d2", api_host="0.0.0.0", api_token="t")
    create_app(s2)  # wirft nicht


# ---------------- Verbesserung #4: eigenes Szenario prüfen + starten ----------------
def test_scenario_validate_endpoint(client):
    good = {"id": "mini", "targets": [{"name": "web01", "command": ["python3", "-m", "http.server", "8080"]}],
            "objectives": [{"id": "o", "team": "RED", "kind": "red_open_port",
                            "description": "x", "params": {"target": "web01", "port": 8080}}]}
    assert client.post("/api/scenarios/validate", json=good).json()["ok"] is True
    bad = {"id": "X", "targets": [], "objectives": []}
    r = client.post("/api/scenarios/validate", json=bad).json()
    assert r["ok"] is False and r["error"]


def test_create_simulation_from_custom(client):
    red = client.post("/api/agents", json={**RED_AGENT, "name": "red-cust",
                      "tool_permissions": ["recon.port_scan"]}).json()["id"]
    custom = {"id": "cust1", "name": "Custom", "targets": [
        {"name": "web01", "command": ["python3", "-m", "http.server", "8080"]}],
        "objectives": [{"id": "r", "team": "RED", "kind": "red_open_port", "description": "p",
                        "params": {"target": "web01", "port": 8080}}]}
    r = client.post("/api/simulations", json={"custom": custom, "agent_ids": [red], "name": "C"})
    assert r.status_code == 201, r.text
    assert r.json()["scenario"] == "cust1"
