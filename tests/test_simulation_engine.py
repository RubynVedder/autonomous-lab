"""Phase 5 – Simulations-Engine: Lebenszyklus + Objective-Bewertung aus Fakten (Fake-Sandbox)."""
import pytest

from autonomous_lab.agents import AgentService
from autonomous_lab.domain import EventType
from autonomous_lab.schemas import AgentCreate
from autonomous_lab.simulation.engine import Conflict, SimulationEngine, SimulationError
from autonomous_lab.tools.executor import ToolExecutor


class FakeSandbox:
    def __init__(self):
        self.started = []
        self.torn = []

    def start_simulation_env(self, sim_id, agents, targets):
        tmap = {t.name: f"10.0.0.{i + 10}" for i, t in enumerate(targets)}
        amap = {a.id: f"{sim_id}-{a.name}" for a in agents}
        self.started.append(sim_id)
        return {"network": f"al-sim-{sim_id}", "bridge": "br", "targets": tmap, "agents": amap}

    def teardown_simulation(self, sim_id):
        self.torn.append(sim_id)
        return {"removed": []}

    def exec_tool(self, *a, **k):
        raise AssertionError("in diesem Test nicht genutzt")


@pytest.fixture
def engine(sm, events):
    agents = AgentService(sm, events)
    sb = FakeSandbox()
    ex = ToolExecutor(events, sb, agents)
    eng = SimulationEngine(sm, events, sb, agents, ex)
    return eng, agents, sb


def _agent(agents, name, team, role):
    return agents.create(AgentCreate(name=name, team=team, role=role, model="x:latest",
                                     tool_permissions=["recon.port_scan"]))


def test_create_requires_needed_teams(engine):
    eng, agents, _ = engine
    red = _agent(agents, "red-1", "RED", "RED_OPERATOR")
    # recon-basics hat RED- und BLUE-Objectives → nur Red reicht nicht.
    with pytest.raises(SimulationError):
        eng.create(scenario_id="recon-basics", agent_ids=[red.id])


def test_full_lifecycle_and_scoring(engine):
    eng, agents, sb = engine
    red = _agent(agents, "red-1", "RED", "RED_OPERATOR")
    blue = _agent(agents, "blue-1", "BLUE", "BLUE_SOC_ANALYST")
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id], name="Lauf 1")
    assert sim.state == "CREATED"

    info = eng.start(sim.id)
    assert info["state"] == "RUNNING" and "web01" in info["targets"]
    assert sb.started == [sim.id]

    # Fakten einspielen, als hätten die Werkzeuge gelaufen (Engine bewertet NUR solche Fakten).
    web_ip = info["targets"]["web01"]
    eng.events.append(EventType.TOOL_RESULT, "tool.result", simulation_id=sim.id, team="RED",
                      agent_id=red.id, status="OK",
                      payload={"target": "web01", "facts": {"kind": "host_state", "up": True}})
    eng.events.append(EventType.TOOL_RESULT, "tool.result", simulation_id=sim.id, team="RED",
                      agent_id=red.id, status="OK",
                      payload={"target": "web01", "facts": {"kind": "open_ports",
                               "open_ports": [{"port": 8080, "state": "open"}], "count": 1}})
    eng.events.append(EventType.TOOL_RESULT, "tool.result", simulation_id=sim.id, team="BLUE",
                      agent_id=blue.id, status="OK",
                      payload={"target": "web01", "facts": {"kind": "open_ports",
                               "open_ports": [{"port": 8080, "state": "open"}], "count": 1}})

    res = eng.evaluate(sim.id)
    met = {o["id"]: o["met"] for o in res["objectives"]}
    assert met["r-up"] and met["r-port"] and met["b-inv"]
    assert met["r-http"] is False                       # kein HTTP-Fakt eingespielt
    assert res["red_score"] == 15 and res["blue_score"] == 10   # 5+10 bzw. 10
    assert web_ip.startswith("10.0.0.")

    out = eng.stop(sim.id)
    assert out["state"] == "COMPLETED" and sb.torn == [sim.id]
    assert eng.get(sim.id).result["red_score"] == 15


def test_tool_only_runs_when_running(engine):
    eng, agents, _ = engine
    red = _agent(agents, "red-1", "RED", "RED_OPERATOR")
    blue = _agent(agents, "blue-1", "BLUE", "BLUE_SOC_ANALYST")
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id])
    with pytest.raises(Conflict):
        eng.run_tool(sim.id, red.id, "recon.port_scan", {"target": "web01"})  # noch CREATED


def test_cross_team_fact_does_not_count(engine):
    """Ein Red-Fakt darf kein Blue-Objective erfüllen und umgekehrt."""
    eng, agents, _ = engine
    red = _agent(agents, "red-1", "RED", "RED_OPERATOR")
    blue = _agent(agents, "blue-1", "BLUE", "BLUE_SOC_ANALYST")
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id])
    eng.start(sim.id)
    # Nur ein RED-Portfakt – das BLUE-Inventar-Objective (b-inv) bleibt offen.
    eng.events.append(EventType.TOOL_RESULT, "tool.result", simulation_id=sim.id, team="RED",
                      agent_id=red.id, status="OK",
                      payload={"target": "web01", "facts": {"kind": "open_ports",
                               "open_ports": [{"port": 8080}], "count": 1}})
    res = eng.evaluate(sim.id)
    met = {o["id"]: o["met"] for o in res["objectives"]}
    assert met["r-port"] and not met["b-inv"]
