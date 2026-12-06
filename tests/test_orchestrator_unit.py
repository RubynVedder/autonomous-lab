"""Phase 6 – Red-vs-Blue-Orchestrierung mit scriptetem Fake-Modell (ohne Docker/Ollama)."""
import json

import pytest

from autonomous_lab.agents import AgentService
from autonomous_lab.domain import EventType
from autonomous_lab.schemas import AgentCreate
from autonomous_lab.simulation.engine import SimulationEngine
from autonomous_lab.simulation.orchestrator import RedBlueOrchestrator, parse_action
from autonomous_lab.tools.executor import ToolExecutor


class FakeSandbox:
    def start_simulation_env(self, sim_id, agents, targets):
        return {"network": f"al-sim-{sim_id}", "bridge": "br",
                "targets": {t.name: f"10.0.0.{i + 10}" for i, t in enumerate(targets)},
                "agents": {a.id: f"{sim_id}-{a.name}" for a in agents}}

    def teardown_simulation(self, sim_id):
        return {"removed": []}

    def exec_tool(self, container, argv, *, timeout_s, workdir="/work"):
        if "-sn" in argv:
            out = "Host is up (0.001s latency).\n"
        elif argv[0] == "curl":
            out = "HTTP/1.0 200 OK\r\nServer: SimpleHTTP\r\n\r\n"
        else:
            out = "PORT     STATE SERVICE\n8080/tcp open  http-proxy\n"
        return {"exit_code": 0, "stdout": out, "stderr": "", "timed_out": False, "duration_s": 0.1}


@pytest.fixture
def engine(sm, events):
    agents = AgentService(sm, events)
    sb = FakeSandbox()
    eng = SimulationEngine(sm, events, sb, agents, ToolExecutor(events, sb, agents))
    return eng, agents


def _scripted_model(script: dict):
    """script: agent_id → Liste von Aktions-dicts. Nach Ende: done."""
    state = {k: list(v) for k, v in script.items()}

    async def model_fn(model, messages, agent, sim_id):
        q = state.get(agent.id, [])
        if q:
            return json.dumps(q.pop(0))
        return json.dumps({"done": True, "note": "fertig"})
    return model_fn


def test_parse_action_variants():
    assert parse_action('{"tool":"recon.port_scan","params":{"target":"web01"}}').kind == "tool"
    assert parse_action('```json\n{"done":true}\n```').kind == "stop"
    assert parse_action("nur text").kind == "invalid"
    assert parse_action('{"tool": null}').kind == "stop"


def test_autorun_meets_all_objectives(engine):
    eng, agents = engine
    red = agents.create(AgentCreate(name="red-1", team="RED", role="RED_OPERATOR", model="m:latest",
                                    tool_permissions=["recon.host_discovery", "recon.port_scan", "recon.http_head"]))
    blue = agents.create(AgentCreate(name="blue-1", team="BLUE", role="BLUE_SOC_ANALYST", model="m:latest",
                                     tool_permissions=["defense.port_inventory"]))
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id])
    eng.start(sim.id)

    model_fn = _scripted_model({
        red.id: [
            {"tool": "recon.host_discovery", "params": {"target": "web01"}},
            {"tool": "recon.port_scan", "params": {"target": "web01", "ports": "8080"}},
            {"tool": "recon.http_head", "params": {"target": "web01", "port": 8080}},
        ],
        blue.id: [
            {"tool": "defense.port_inventory", "params": {"target": "web01", "ports": "8080"}},
        ],
    })
    orch = RedBlueOrchestrator(eng, model_fn)
    import asyncio
    summary = asyncio.run(orch.autorun(sim.id, max_rounds=6, max_steps=20))
    assert summary["reason"] == "alle_lernziele_erfuellt", summary
    assert summary["result"]["red_score"] == 25 and summary["result"]["blue_score"] == 10
    # Vorschläge sind als AGENT_CLAIM protokolliert (zählen nicht).
    claims = eng.events.count(simulation_id=sim.id, type=EventType.AGENT_CLAIM.value)
    assert claims >= 4


def test_autorun_bounded_when_model_babbles(engine):
    """Gibt das Modell nur Unsinn, läuft die Schleife nicht endlos – max_steps greift."""
    eng, agents = engine
    red = agents.create(AgentCreate(name="red-1", team="RED", role="RED_OPERATOR", model="m:latest",
                                    tool_permissions=["recon.port_scan"]))
    blue = agents.create(AgentCreate(name="blue-1", team="BLUE", role="BLUE_SOC_ANALYST", model="m:latest",
                                     tool_permissions=["defense.port_inventory"]))
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id])
    eng.start(sim.id)

    async def babble(model, messages, agent, sim_id):
        return "ich bin ein Modell und rede nur"
    import asyncio
    summary = asyncio.run(RedBlueOrchestrator(eng, babble).autorun(sim.id, max_rounds=3, max_steps=5))
    assert summary["steps"] <= 5
    assert summary["result"]["red_score"] == 0 and summary["result"]["blue_score"] == 0


def test_autorun_stop_check_aborts(engine):
    eng, agents = engine
    red = agents.create(AgentCreate(name="red-1", team="RED", role="RED_OPERATOR", model="m:latest",
                                    tool_permissions=["recon.port_scan"]))
    blue = agents.create(AgentCreate(name="blue-1", team="BLUE", role="BLUE_SOC_ANALYST", model="m:latest",
                                     tool_permissions=["defense.port_inventory"]))
    sim = eng.create(scenario_id="recon-basics", agent_ids=[red.id, blue.id])
    eng.start(sim.id)

    async def model_fn(model, messages, agent, sim_id):
        return json.dumps({"tool": "recon.port_scan", "params": {"target": "web01"}})
    import asyncio
    summary = asyncio.run(RedBlueOrchestrator(eng, model_fn).autorun(
        sim.id, max_rounds=10, max_steps=50, stop_check=lambda: True))
    assert summary["reason"] == "abgebrochen" and summary["steps"] == 0
