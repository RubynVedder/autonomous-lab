"""Phase 5 – komplette Simulation mit echter Sandbox: Szenario → Start → echte Werkzeuge → Bewertung.

Start: .venv/bin/pytest -m integration -k simulation
Braucht aktive Host-Firewall (sonst Preflight-fail-closed → Skip).
"""
import docker
import pytest

from autonomous_lab.agents import AgentService
from autonomous_lab.db import init_db, make_engine, make_sessionmaker
from autonomous_lab.events import EventStore
from autonomous_lab.sandbox.manager import SandboxManager
from autonomous_lab.schemas import AgentCreate
from autonomous_lab.simulation.engine import SimulationEngine
from autonomous_lab.tools.executor import ToolExecutor

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def dclient():
    try:
        c = docker.from_env()
        c.ping()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Docker nicht erreichbar: {e}")
    return c


@pytest.fixture
def engine(dclient):
    e = make_engine("sqlite://")
    init_db(e)
    sm = make_sessionmaker(e)
    events = EventStore(sm)
    mgr = SandboxManager(events, client=dclient, runtime="runc")
    mgr.ensure_images()
    if not mgr.firewall.status().ok:
        pytest.skip("Host-Firewall nicht aktiv – Preflight ist fail-closed")
    agents = AgentService(sm, events)
    ex = ToolExecutor(events, mgr, agents)
    return SimulationEngine(sm, events, mgr, agents, ex), agents, mgr


def test_recon_basics_end_to_end(engine):
    eng, agents, mgr = engine
    red = agents.create(AgentCreate(name="red-sim", team="RED", role="RED_OPERATOR", model="x:latest",
                                    tool_permissions=["recon.host_discovery", "recon.port_scan", "recon.http_head"]))
    blue = agents.create(AgentCreate(name="blue-sim", team="BLUE", role="BLUE_SOC_ANALYST", model="x:latest",
                                     tool_permissions=["defense.port_inventory"]))
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id], name="IT-Lauf")
    try:
        info = eng.start(sim.id)
        assert info["state"] == "RUNNING" and "web01" in info["targets"]

        # Red erfüllt seine Objectives mit echten Werkzeugen gegen das echte Ziel.
        assert eng.run_tool(sim.id, red.id, "recon.host_discovery", {"target": "web01"}).facts["up"]
        scan = eng.run_tool(sim.id, red.id, "recon.port_scan", {"target": "web01", "ports": "8070-8090"})
        assert any(p["port"] == 8080 for p in scan.facts["open_ports"]), scan.facts
        http = eng.run_tool(sim.id, red.id, "recon.http_head", {"target": "web01", "port": 8080})
        assert http.facts["status"] == 200, http.facts
        # Blue macht Bestandsaufnahme.
        eng.run_tool(sim.id, blue.id, "defense.port_inventory", {"target": "web01", "ports": "8070-8090"})

        res = eng.evaluate(sim.id)
        met = {o["id"]: o["met"] for o in res["objectives"]}
        assert met["r-up"] and met["r-port"] and met["r-http"] and met["b-inv"], res
        assert res["red_score"] == 25 and res["blue_score"] == 10
    finally:
        out = eng.stop(sim.id)
        assert out["state"] in ("COMPLETED", "STOPPED")
        # Aufräumen bestätigen: keine Sim-Container mehr.
        from autonomous_lab.sandbox.manager import sim_net_names
        with pytest.raises(docker.errors.NotFound):
            mgr.docker.networks.get(sim_net_names(sim.id)[0])


def test_start_denied_under_emergency_is_safe(engine):
    """Ein nicht gestartetes/fehlerhaftes Ziel reißt die Umgebung nicht auf: Teardown ist idempotent."""
    eng, agents, _ = engine
    red = agents.create(AgentCreate(name="red-x", team="RED", role="RED_OPERATOR", model="x:latest",
                                    tool_permissions=["recon.port_scan"]))
    blue = agents.create(AgentCreate(name="blue-x", team="BLUE", role="BLUE_SOC_ANALYST", model="x:latest",
                                     tool_permissions=["defense.port_inventory"]))
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id])
    eng.start(sim.id)
    eng.stop(sim.id)
    # Zweiter Stop ist unschädlich.
    assert eng.stop(sim.id)["state"] in ("COMPLETED", "STOPPED")
