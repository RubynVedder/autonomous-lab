"""Phase 4 – Tool Execution Manager: Policy-Gate + Ausführung + Fakten + Audit (Fake-Sandbox)."""
import pytest

from autonomous_lab.agents import AgentService
from autonomous_lab.domain import EventType
from autonomous_lab.schemas import AgentCreate
from autonomous_lab.tools.executor import SimContext, ToolExecutor


class FakeSandbox:
    def __init__(self, output: str = "", exit_code: int = 0, timed_out: bool = False):
        self.output = output
        self.exit_code = exit_code
        self.timed_out = timed_out
        self.ran: list[list[str]] = []

    def exec_tool(self, container, argv, *, timeout_s, workdir="/work"):
        self.ran.append(argv)
        return {"exit_code": 124 if self.timed_out else self.exit_code,
                "stdout": self.output, "stderr": "", "timed_out": self.timed_out, "duration_s": 0.3}


@pytest.fixture
def agent_service(sm, events):
    return AgentService(sm, events)


def _mk_agent(svc, **over):
    data = dict(name="red-op-1", team="RED", role="RED_OPERATOR", model="small:latest",
                tool_permissions=["recon.port_scan"], max_tool_calls=3)
    data.update(over)
    return svc.create(AgentCreate(**data))


NMAP = "PORT   STATE SERVICE\n22/tcp open  ssh\n80/tcp open  http\n"


def test_execute_allowed_runs_and_extracts_facts(agent_service, events):
    a = _mk_agent(agent_service)
    sb = FakeSandbox(output=NMAP)
    ex = ToolExecutor(events, sb, agent_service)
    ctx = SimContext("sim-123456", "al-sim-x-red-op-1", {"web01": "10.0.0.5"})
    out = ex.execute(a.id, "recon.port_scan", {"target": "web01", "ports": "22,80"}, ctx)
    assert out.allowed and out.exit_code == 0
    assert out.facts["kind"] == "open_ports" and out.facts["count"] == 2
    assert sb.ran and "10.0.0.5" in sb.ran[0]
    # Audit: Policy-Freigabe, Ausführung, Ergebnis mit Fakten.
    actions = [e.action for e in events.list(agent_id=a.id)]
    assert "tool.policy" in actions and "tool.exec" in actions and "tool.result" in actions
    res = [e for e in events.list(agent_id=a.id) if e.action == "tool.result"][-1]
    assert res.payload["facts"]["count"] == 2


def test_execute_denied_does_not_run(agent_service, events):
    a = _mk_agent(agent_service)
    sb = FakeSandbox(output=NMAP)
    ex = ToolExecutor(events, sb, agent_service)
    ctx = SimContext("sim-123456", "cont", {"db01": "10.0.0.2"})  # web01 nicht im Ziel-Set
    out = ex.execute(a.id, "recon.port_scan", {"target": "web01"}, ctx)
    assert not out.allowed and sb.ran == []
    denied = [e for e in events.list(agent_id=a.id) if e.action == "tool.policy"][-1]
    assert denied.status == "DENIED"


def test_call_budget_enforced_across_executions(agent_service, events):
    a = _mk_agent(agent_service, max_tool_calls=2)
    sb = FakeSandbox(output=NMAP)
    ex = ToolExecutor(events, sb, agent_service)
    ctx = SimContext("sim-123456", "cont", {"web01": "10.0.0.5"})
    for _ in range(2):
        assert ex.execute(a.id, "recon.port_scan", {"target": "web01"}, ctx).allowed
    # drittes Mal: Budget erschöpft
    out = ex.execute(a.id, "recon.port_scan", {"target": "web01"}, ctx)
    assert not out.allowed and "Budget" in out.reason
    assert len(sb.ran) == 2


def test_timeout_reported(agent_service, events):
    a = _mk_agent(agent_service)
    sb = FakeSandbox(timed_out=True)
    ex = ToolExecutor(events, sb, agent_service)
    ctx = SimContext("sim-123456", "cont", {"web01": "10.0.0.5"})
    out = ex.execute(a.id, "recon.port_scan", {"target": "web01"}, ctx)
    assert out.allowed and out.timed_out and out.reason == "TIMEOUT"


def test_rate_limit_blocks_flood(agent_service, events):
    a = _mk_agent(agent_service, max_tool_calls=1000)
    sb = FakeSandbox(output=NMAP)
    clock = {"t": 0.0}
    ex = ToolExecutor(events, sb, agent_service, rate_max=3, rate_window_s=60.0, clock=lambda: clock["t"])
    ctx = SimContext("sim-123456", "cont", {"web01": "10.0.0.5"})
    # 3 Ausführungen erlaubt, die 4. im selben Fenster wird gedrosselt.
    for _ in range(3):
        assert ex.execute(a.id, "recon.port_scan", {"target": "web01"}, ctx).allowed
    out = ex.execute(a.id, "recon.port_scan", {"target": "web01"}, ctx)
    assert not out.allowed and "Rate-Limit" in out.reason
    assert len(sb.ran) == 3
    # Nach Ablauf des Fensters wieder erlaubt.
    clock["t"] = 61.0
    assert ex.execute(a.id, "recon.port_scan", {"target": "web01"}, ctx).allowed
    # Drosselung ist als Sicherheitsereignis protokolliert.
    assert any(e.action == "tool.rate_limited" for e in events.list(agent_id=a.id))
