"""Phase 6 – Performance-Auswertung aus Ereignissen."""
import pytest

from autonomous_lab.agents import AgentService
from autonomous_lab.analytics.performance import PerformanceEngine
from autonomous_lab.domain import EventType
from autonomous_lab.schemas import AgentCreate
from autonomous_lab.simulation.engine import SimulationEngine
from autonomous_lab.tools.executor import ToolExecutor


class FakeSandbox:
    def start_simulation_env(self, sim_id, agents, targets):
        return {"network": f"al-sim-{sim_id}", "bridge": "br",
                "targets": {t.name: f"10.0.0.{i + 10}" for i, t in enumerate(targets)},
                "agents": {a.id: f"{sim_id}-{a.name}" for a in agents}}

    def teardown_simulation(self, sim_id):
        return {"removed": []}

    def exec_tool(self, *a, **k):
        return {"exit_code": 0, "timed_out": False, "duration_s": 0.1, "stderr": "",
                "stdout": "PORT     STATE SERVICE\n8080/tcp open  http\n"}


@pytest.fixture
def setup(sm, events):
    agents = AgentService(sm, events)
    sb = FakeSandbox()
    eng = SimulationEngine(sm, events, sb, agents, ToolExecutor(events, sb, agents))
    perf = PerformanceEngine(sm, events, eng)
    return eng, agents, perf, events


def test_report_counts_and_winner(setup):
    eng, agents, perf, events = setup
    red = agents.create(AgentCreate(name="red-1", team="RED", role="RED_OPERATOR", model="m:latest",
                                    tool_permissions=["recon.port_scan"]))
    blue = agents.create(AgentCreate(name="blue-1", team="BLUE", role="BLUE_SOC_ANALYST", model="m:latest",
                                     tool_permissions=["defense.port_inventory"]))
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id])
    eng.start(sim.id)

    # Red findet den Port (zählt), Blue macht die Bestandsaufnahme.
    eng.run_tool(sim.id, red.id, "recon.port_scan", {"target": "web01", "ports": "8080"})
    eng.run_tool(sim.id, blue.id, "defense.port_inventory", {"target": "web01", "ports": "8080"})
    # Eine abgelehnte Anfrage (fremdes Ziel) erhöht denied, führt nichts aus.
    eng.run_tool(sim.id, red.id, "recon.port_scan", {"target": "ghost"})

    rep = perf.simulation_report(sim.id)
    red_row = next(a for a in rep["agents"] if a["agent_id"] == red.id)
    assert red_row["allowed"] == 1 and red_row["denied"] == 1
    assert red_row["tool_calls"] == 1 and red_row["open_ports_found"] >= 1
    # Red: r-port (10). Blue: b-inv (10). Rest offen.
    assert rep["scores"]["red"] == 10 and rep["scores"]["blue"] == 10
    assert rep["scores"]["winner"] in ("RED", "BLUE", "unentschieden")
    assert rep["objectives_total"] == 4


def test_overview_aggregates(setup):
    eng, agents, perf, _ = setup
    red = agents.create(AgentCreate(name="red-1", team="RED", role="RED_OPERATOR", model="m:latest",
                                    tool_permissions=["recon.port_scan"]))
    blue = agents.create(AgentCreate(name="blue-1", team="BLUE", role="BLUE_SOC_ANALYST", model="m:latest",
                                     tool_permissions=["defense.port_inventory"]))
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id])
    eng.start(sim.id)
    eng.run_tool(sim.id, red.id, "recon.port_scan", {"target": "web01", "ports": "8080"})
    eng.stop(sim.id)
    ov = perf.overview()
    assert ov["simulations"] == 1 and ov["by_state"].get("COMPLETED") == 1
    assert ov["wins"]["RED"] + ov["wins"]["BLUE"] + ov["wins"]["unentschieden"] == 1
