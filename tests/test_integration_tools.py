"""Phase 4 – echte Werkzeugausführung in der Sandbox gegen ein Ziel im isolierten Netz.

Start: .venv/bin/pytest -m integration -k tools
Prüft, dass ein Policy-freigegebenes Werkzeug (nmap connect-scan) wirklich im gehärteten
Agenten-Container läuft und offene Ports eines Sim-Ziels als Fakten erkannt werden.
"""
import secrets

import docker
import pytest

from autonomous_lab.agents import AgentService
from autonomous_lab.db import init_db, make_engine, make_sessionmaker
from autonomous_lab.events import EventStore
from autonomous_lab.sandbox.hardening import HardeningProfile
from autonomous_lab.sandbox.manager import TOOLS_IMAGE, SandboxManager
from autonomous_lab.schemas import AgentCreate
from autonomous_lab.tools.executor import SimContext, ToolExecutor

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
def lab(dclient):
    e = make_engine("sqlite://")
    init_db(e)
    sm = make_sessionmaker(e)
    events = EventStore(sm)
    mgr = SandboxManager(events, client=dclient, runtime="runc")
    mgr.ensure_images()
    agents = AgentService(sm, events)
    yield mgr, agents, events, ToolExecutor(events, mgr, agents)


@pytest.fixture
def sim_net(lab):
    mgr = lab[0]
    tag = secrets.token_hex(3)
    n = mgr._network(f"al-sim-tl{tag}", f"alzc-tl{tag}", internal=True, labels={"al.zone": "sim-test"})
    yield n
    n.reload()
    for cid in (n.attrs.get("Containers") or {}):
        try:
            mgr.docker.containers.get(cid).remove(force=True)
        except docker.errors.NotFound:
            pass
    n.remove()


def test_port_scan_finds_open_service(lab, sim_net):
    mgr, agents, _events, ex = lab
    # Ziel: HTTP-Server auf 8080 (unprivilegierter Port, Nicht-root).
    target = mgr.start_container(
        name=f"{sim_net.name}-web01", image=TOOLS_IMAGE, network=sim_net, profile=HardeningProfile(),
        labels={"al.zone": "sim-test"}, command=["python3", "-m", "http.server", "8080", "-d", "/work"])
    agent_c = mgr.start_container(
        name=f"{sim_net.name}-red", image=TOOLS_IMAGE, network=sim_net, profile=HardeningProfile(),
        labels={"al.zone": "sim-test"})
    target_ip = mgr.ip_of(target, sim_net)

    a = agents.create(AgentCreate(name="red-op-it", team="RED", role="RED_OPERATOR",
                                  model="x:latest", tool_permissions=["recon.port_scan", "recon.host_discovery"],
                                  max_tool_calls=10))
    ctx = SimContext(simulation_id="itsim01", agent_container=agent_c.name, targets={"web01": target_ip})

    # 1. Host-Erkennung
    up = ex.execute(a.id, "recon.host_discovery", {"target": "web01"}, ctx)
    assert up.allowed and up.facts["up"] is True, up

    # 2. Port-Scan findet 8080 offen
    scan = ex.execute(a.id, "recon.port_scan", {"target": "web01", "ports": "8070-8090"}, ctx)
    assert scan.allowed and scan.exit_code == 0, (scan.reason, scan.stderr[:300])
    assert scan.facts["kind"] == "open_ports"
    assert any(p["port"] == 8080 for p in scan.facts["open_ports"]), scan.facts


def test_tool_cannot_hit_unknown_target(lab, sim_net):
    mgr, agents, _events, ex = lab
    agent_c = mgr.start_container(
        name=f"{sim_net.name}-red2", image=TOOLS_IMAGE, network=sim_net, profile=HardeningProfile(),
        labels={"al.zone": "sim-test"})
    a = agents.create(AgentCreate(name="red-op-it2", team="RED", role="RED_OPERATOR",
                                  model="x:latest", tool_permissions=["recon.port_scan"]))
    # Ziel-Set leer → Policy lehnt ab, nichts läuft.
    ctx = SimContext(simulation_id="itsim02", agent_container=agent_c.name, targets={})
    out = ex.execute(a.id, "recon.port_scan", {"target": "8.8.8.8"}, ctx)
    assert not out.allowed
