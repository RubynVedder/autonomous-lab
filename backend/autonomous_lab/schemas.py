from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .domain import ROLE_TEAM, AgentStatus, Role, Team

NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{1,62}$"


class AgentCreate(BaseModel):
    name: str = Field(pattern=NAME_PATTERN)
    team: Team
    role: Role
    model: str = Field(min_length=1, max_length=200)
    system_prompt: str = Field(default="", max_length=20000)
    role_description: str = Field(default="", max_length=5000)
    tool_permissions: list[str] = Field(default_factory=list, max_length=100)
    cpu_limit: float = Field(default=1.0, gt=0, le=8)
    memory_limit_mb: int = Field(default=1024, ge=128, le=16384)
    max_tool_calls: int = Field(default=50, ge=0, le=10000)
    time_budget_s: int = Field(default=1800, ge=10, le=86400)

    @model_validator(mode="after")
    def role_matches_team(self):
        if ROLE_TEAM[self.role] != self.team:
            raise ValueError(f"Rolle {self.role} gehört nicht zu Team {self.team}")
        if self.team == Team.WHITE:
            raise ValueError("White Team ist deterministisch und wird nicht als LLM-Agent angelegt")
        return self


class AgentUpdate(BaseModel):
    """Was man nachträglich ändern darf. Team/Rolle sind fest."""
    model: str | None = Field(default=None, min_length=1, max_length=200)
    system_prompt: str | None = Field(default=None, max_length=20000)
    role_description: str | None = Field(default=None, max_length=5000)
    tool_permissions: list[str] | None = Field(default=None, max_length=100)
    cpu_limit: float | None = Field(default=None, gt=0, le=8)
    memory_limit_mb: int | None = Field(default=None, ge=128, le=16384)
    max_tool_calls: int | None = Field(default=None, ge=0, le=10000)
    time_budget_s: int | None = Field(default=None, ge=10, le=86400)


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    team: Team
    role: Role
    model: str
    system_prompt: str
    role_description: str
    tool_permissions: list[str]
    cpu_limit: float
    memory_limit_mb: int
    max_tool_calls: int
    time_budget_s: int
    status: AgentStatus
    created_at: datetime
    updated_at: datetime


class StatusChange(BaseModel):
    status: AgentStatus
    reason: str = Field(default="", max_length=500)


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    seq: int
    id: str
    ts: datetime
    type: str
    simulation_id: str | None
    agent_id: str | None
    team: str | None
    action: str
    tool_id: str | None
    parameters: dict
    status: str
    result_ref: str | None
    duration_ms: float | None
    resources: dict
    payload: dict
    prev_hash: str
    hash: str


class ChatMessage(BaseModel):
    role: str = Field(pattern=r"^(system|user|assistant|tool)$")
    content: str


class ModelCallRequest(BaseModel):
    agent_id: str | None = None
    model: str
    messages: list[ChatMessage]
    priority: int = Field(default=5, ge=0, le=9, description="0 = höchste Priorität")
    timeout_s: float | None = Field(default=None, gt=0, le=3600)
    options: dict = Field(default_factory=dict)


class SimulationSandboxStart(BaseModel):
    agent_ids: list[str] = Field(min_length=1, max_length=12)


# ---------------- Werkzeuge (Phase 4) ----------------
class ToolPreviewIn(BaseModel):
    agent_id: str
    tool_id: str = Field(min_length=1, max_length=80)
    params: dict = Field(default_factory=dict)
    targets: list[str] = Field(default_factory=list, max_length=64)
    simulation_id: str | None = None


# ---------------- Repository-Manager (Phase 4) ----------------
class RepoDiscover(BaseModel):
    url: str = Field(min_length=8, max_length=300)


class RepoStateReason(BaseModel):
    reason: str = Field(default="", max_length=500)


class RepoScanIn(BaseModel):
    # Entweder echte Manifest-Dateien zum Scannen übergeben (Dateiname → Inhalt) …
    files: dict[str, str] | None = Field(default=None)
    # … oder ein manuelles Urteil setzen (Rückwärtskompatibilität).
    verdict: str = Field(default="clean", pattern=r"^(clean|findings|error)$")
    scanner: str = Field(default="", max_length=80)
    findings: list[str] = Field(default_factory=list, max_length=200)
    detail: str = Field(default="", max_length=5000)


# ---------------- Simulationen (Phase 5) ----------------
class SimulationCreate(BaseModel):
    agent_ids: list[str] = Field(min_length=1, max_length=12)
    scenario_id: str | None = Field(default=None, max_length=80)
    custom: dict | None = None
    name: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def need_scenario(self):
        if not self.scenario_id and not self.custom:
            raise ValueError("scenario_id oder custom nötig")
        return self


class SimulationToolRun(BaseModel):
    agent_id: str
    tool_id: str = Field(min_length=1, max_length=80)
    params: dict = Field(default_factory=dict)


class AutorunIn(BaseModel):
    max_rounds: int = Field(default=6, ge=1, le=30)
    max_steps: int = Field(default=40, ge=1, le=300)
