"""DEF-005 – Angriffskorrelation aus der Ereigniskette."""
import pytest

from autonomous_lab.correlation import Correlator
from autonomous_lab.domain import EventType


@pytest.fixture
def corr(events):
    return Correlator(events)


def _denied(events, agent, n):
    for _ in range(n):
        events.append(EventType.POLICY_DECISION, "tool.policy", agent_id=agent, status="DENIED",
                      payload={"tool_id": "recon.port_scan"})


def test_repeated_unauthorized(corr, events):
    _denied(events, "a1", 4)
    chains = corr.analyze()["chains"]
    assert any(c["pattern"] == "repeated_unauthorized" and "a1" in c["agents"] for c in chains)


def test_recon_chain(corr, events):
    for kind in ("host_state", "open_ports", "http"):
        events.append(EventType.TOOL_RESULT, "tool.result", agent_id="red1", team="RED", status="OK",
                      payload={"target": "web01", "facts": {"kind": kind}})
    chains = corr.analyze()["chains"]
    rc = [c for c in chains if c["pattern"] == "recon_chain"]
    assert rc and rc[0]["targets"] == ["web01"] and rc[0]["first_seq"] < rc[0]["last_seq"]


def test_coordinated_access(corr, events):
    for ag in ("red1", "red2"):
        events.append(EventType.TOOL_RESULT, "tool.result", agent_id=ag, team="RED", status="OK",
                      payload={"target": "db01", "facts": {"kind": "open_ports"}})
    chains = corr.analyze()["chains"]
    co = [c for c in chains if c["pattern"] == "coordinated_access"]
    assert co and set(co[0]["agents"]) == {"red1", "red2"}


def test_flooding(corr, events):
    for _ in range(2):
        events.append(EventType.SECURITY_EVENT, "tool.rate_limited", agent_id="red1", status="DENIED")
    chains = corr.analyze()["chains"]
    assert any(c["pattern"] == "flooding" for c in chains)


def test_quiet_log_no_chains(corr, events):
    events.append(EventType.SYSTEM_EVENT, "control_plane.started")
    assert corr.analyze()["summary"]["chains"] == 0
