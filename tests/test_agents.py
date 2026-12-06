import pytest
from pydantic import ValidationError

from autonomous_lab.agents import AgentService, Conflict, NotFound
from autonomous_lab.domain import AgentStatus as S
from autonomous_lab.domain import can_transition
from autonomous_lab.schemas import AgentCreate, AgentUpdate


@pytest.fixture
def svc(sm, events):
    return AgentService(sm, events)


def red(name="red-recon-01", **kw):
    return AgentCreate(name=name, team="RED", role="RED_RECON", model="small:latest", **kw)


def test_create_and_get(svc, events):
    a = svc.create(red(tool_permissions=["nmap"]))
    got = svc.get(a.id)
    assert got.team == "RED" and got.status == "IDLE" and got.tool_permissions == ["nmap"]
    assert events.list(agent_id=a.id)[0].action == "agent.created"


@pytest.mark.parametrize("team,role", [("RED", "BLUE_SOC_ANALYST"), ("BLUE", "RED_OPERATOR")])
def test_role_must_match_team(team, role):
    with pytest.raises(ValidationError, match="gehört nicht"):
        AgentCreate(name="x-1", team=team, role=role, model="m")


def test_white_team_not_llm_agent():
    with pytest.raises(ValidationError, match="deterministisch"):
        AgentCreate(name="white-1", team="WHITE", role="WHITE_OBSERVER", model="m")


@pytest.mark.parametrize("name", ["Red Agent", "../etc", "a", "x" * 70, "-abc"])
def test_bad_names_rejected(name):
    with pytest.raises(ValidationError):
        red(name=name)


def test_limits_validated():
    with pytest.raises(ValidationError):
        red(memory_limit_mb=64)
    with pytest.raises(ValidationError):
        red(cpu_limit=0)


def test_duplicate_name(svc):
    svc.create(red())
    with pytest.raises(Conflict):
        svc.create(red())


def test_status_flow(svc, events):
    a = svc.create(red())
    for st in (S.INITIALIZING, S.THINKING, S.EXECUTING, S.ANALYZING, S.COMPLETED, S.IDLE):
        svc.set_status(a.id, st)
    assert svc.get(a.id).status == "IDLE"
    with pytest.raises(Conflict, match="nicht erlaubt"):
        svc.set_status(a.id, S.EXECUTING)
    status_events = [e for e in events.list(agent_id=a.id) if e.action == "agent.status"]
    assert len(status_events) == 6


def test_failed_and_blocked_reachable_everywhere():
    for st in S:
        assert can_transition(st, S.FAILED) and can_transition(st, S.BLOCKED)


def test_update_only_when_idle(svc):
    a = svc.create(red())
    svc.update(a.id, AgentUpdate(model="other:latest"))
    assert svc.get(a.id).model == "other:latest"
    svc.set_status(a.id, S.INITIALIZING)
    with pytest.raises(Conflict, match="Ruhezustand"):
        svc.update(a.id, AgentUpdate(tool_permissions=["everything"]))


def test_update_cannot_change_team_or_role():
    assert "team" not in AgentUpdate.model_fields and "role" not in AgentUpdate.model_fields


def test_delete_keeps_events(svc, events):
    a = svc.create(red())
    svc.delete(a.id)
    with pytest.raises(NotFound):
        svc.get(a.id)
    assert [e.action for e in events.list(agent_id=a.id)] == ["agent.created", "agent.deleted"]
    assert events.verify().ok
