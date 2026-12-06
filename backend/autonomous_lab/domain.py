"""Feste Begriffe des Labors. Wird von Datenbank, API und Policy gemeinsam genutzt."""
from enum import StrEnum


class Team(StrEnum):
    RED = "RED"
    BLUE = "BLUE"
    WHITE = "WHITE"


class Role(StrEnum):
    RED_COMMANDER = "RED_COMMANDER"
    RED_RECON = "RED_RECON"
    RED_ANALYST = "RED_ANALYST"
    RED_OPERATOR = "RED_OPERATOR"
    BLUE_COMMANDER = "BLUE_COMMANDER"
    BLUE_SOC_ANALYST = "BLUE_SOC_ANALYST"
    BLUE_DETECTION_ENGINEER = "BLUE_DETECTION_ENGINEER"
    BLUE_INCIDENT_RESPONDER = "BLUE_INCIDENT_RESPONDER"
    WHITE_OBSERVER = "WHITE_OBSERVER"


ROLE_TEAM: dict[Role, Team] = {r: Team(r.value.split("_", 1)[0]) for r in Role}


class AgentStatus(StrEnum):
    IDLE = "IDLE"
    INITIALIZING = "INITIALIZING"
    THINKING = "THINKING"
    EXECUTING = "EXECUTING"
    WAITING = "WAITING"
    ANALYZING = "ANALYZING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"


_S = AgentStatus
# Erlaubte Statuswechsel. FAILED und BLOCKED sind von überall erreichbar.
TRANSITIONS: dict[AgentStatus, set[AgentStatus]] = {
    _S.IDLE: {_S.INITIALIZING},
    _S.INITIALIZING: {_S.IDLE, _S.THINKING, _S.WAITING},
    _S.THINKING: {_S.EXECUTING, _S.WAITING, _S.ANALYZING, _S.COMPLETED, _S.IDLE},
    _S.EXECUTING: {_S.ANALYZING, _S.WAITING, _S.THINKING},
    _S.WAITING: {_S.THINKING, _S.EXECUTING, _S.ANALYZING, _S.IDLE, _S.COMPLETED},
    _S.ANALYZING: {_S.THINKING, _S.WAITING, _S.COMPLETED},
    _S.COMPLETED: {_S.IDLE},
    _S.FAILED: {_S.IDLE},
    _S.BLOCKED: {_S.IDLE},
}
for _v in TRANSITIONS.values():
    _v.update({_S.FAILED, _S.BLOCKED})


def can_transition(old: AgentStatus, new: AgentStatus) -> bool:
    return new in TRANSITIONS[old]


class EventType(StrEnum):
    AGENT_CLAIM = "AGENT_CLAIM"
    TOOL_EXECUTION = "TOOL_EXECUTION"
    TOOL_RESULT = "TOOL_RESULT"
    SIMULATION_EVENT = "SIMULATION_EVENT"
    SECURITY_EVENT = "SECURITY_EVENT"
    VALIDATION_RESULT = "VALIDATION_RESULT"
    POLICY_DECISION = "POLICY_DECISION"
    # Systemereignisse (Agent angelegt, Modellaufruf, Not-Aus …)
    SYSTEM_EVENT = "SYSTEM_EVENT"
    MODEL_CALL = "MODEL_CALL"
