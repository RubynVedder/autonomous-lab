// Typisierte Anbindung an die Control Plane (/api). Keine erfundenen Daten: alles kommt vom Backend.

export type Team = "RED" | "BLUE" | "WHITE";
export type AgentStatus =
  | "IDLE" | "INITIALIZING" | "THINKING" | "EXECUTING" | "WAITING"
  | "ANALYZING" | "COMPLETED" | "FAILED" | "BLOCKED";

export const ROLES: Record<"RED" | "BLUE", string[]> = {
  RED: ["RED_COMMANDER", "RED_RECON", "RED_ANALYST", "RED_OPERATOR"],
  BLUE: ["BLUE_COMMANDER", "BLUE_SOC_ANALYST", "BLUE_DETECTION_ENGINEER", "BLUE_INCIDENT_RESPONDER"],
};

export interface Agent {
  id: string; name: string; team: Team; role: string; model: string;
  system_prompt: string; role_description: string; tool_permissions: string[];
  cpu_limit: number; memory_limit_mb: number; max_tool_calls: number; time_budget_s: number;
  status: AgentStatus; created_at: string; updated_at: string;
}

export interface SchedulerStatus {
  halted: boolean; halt_reason: string; concurrency: number; workers_alive: number;
  queued: number; active: { model: string; agent_id: string | null; priority: number; running_s: number }[];
  completed: number; failed: number;
}

export interface Health {
  ok: boolean; version: string;
  database: { ok: boolean; dialect?: string; error?: string };
  ollama: { ok: boolean; version?: string; error?: string };
  redis: { ok: boolean; error?: string };
  scheduler: SchedulerStatus;
  emergency_stop: { active: boolean; since: string } | null;
}

export interface Feature { status: "available" | "partial" | "not_implemented"; phase: number; note?: string }
export type Features = Record<string, Feature>;

export interface Resources {
  cpu_percent: number; cpu_count: number;
  memory: { total_bytes: number; available_bytes: number; used_percent: number };
  gpus: { name: string; util_percent: number; mem_used_mb: number; mem_total_mb: number; temp_c: number }[];
  disk: { total_bytes: number; free_bytes: number };
}

export interface LiveAgent {
  agent_id: string; team: string | null; container: string;
  cpu_percent: number; mem_mb: number; mem_limit_mb: number | null; mem_percent: number | null;
}

export interface Model {
  name: string; size_bytes: number; family: string | null; parameter_size: string | null;
  quantization: string | null; fits_gpu_budget: boolean; strengths: string[];
}
export interface ModelStat {
  model: string; calls: number; ok: number; errors: number; avg_duration_ms: number;
  avg_queue_wait_ms: number; prompt_tokens: number; completion_tokens: number;
}

export interface LabEvent {
  seq: number; id: string; ts: string; type: string; simulation_id: string | null; agent_id: string | null;
  team: string | null; action: string; tool_id: string | null; parameters: Record<string, unknown>;
  status: string; result_ref: string | null; duration_ms: number | null; resources: Record<string, unknown>;
  payload: Record<string, unknown>; prev_hash: string; hash: string;
}
export const EVENT_TYPES = [
  "AGENT_CLAIM", "TOOL_EXECUTION", "TOOL_RESULT", "SIMULATION_EVENT", "SECURITY_EVENT",
  "VALIDATION_RESULT", "POLICY_DECISION", "SYSTEM_EVENT", "MODEL_CALL",
];

export interface ChainVerify {
  ok: boolean; checked: number; head_hash: string; first_bad_seq: number | null; reason: string | null;
  anchors: { ok: boolean; checked: number; problems: string[] };
}

export interface FirewallStatus {
  installed: boolean; tool_secure: boolean; tool_current: boolean; sudo_ok: boolean;
  lab_table: boolean; lockdown: boolean; missing_rules: string[]; error: string | null; ok: boolean;
  drop_counters: Record<string, number>;
}
export interface LabContainer {
  name: string; status: string; image: string; zone: string | null; simulation_id: string | null;
  agent_id: string | null; team: string | null; networks: string[];
  limits: { memory: number; nano_cpus: number; pids: number };
  security: { read_only: boolean; cap_add: string[]; security_opt: string[]; user: string };
}
export interface LabNetwork { name: string; internal: boolean; bridge: string; zone: string | null; subnet: string | null }
export interface SandboxStatus {
  emergency_stop: Health["emergency_stop"];
  firewall: FirewallStatus;
  docker: { ok: boolean; version?: string; security?: string[]; cgroup?: string; runtimes?: string[]; lab_runtime?: string; lab_apparmor?: string; error?: string };
  containers?: LabContainer[]; networks?: LabNetwork[];
}
export interface ProbeResult { check: string; pass: boolean; expect?: string; got?: string; detail: unknown }
export interface Preflight {
  ok: boolean; zone: string; duration_s: number; failures: string[];
  report: {
    firewall: FirewallStatus; hardening: Record<string, string[]>;
    probes: Record<string, { ok: boolean; results?: ProbeResult[]; error?: string }>;
    extra: ProbeResult[];
  };
}

// ---------------- Phase 4: Werkzeuge & Repositories ----------------
export interface ToolParam {
  name: string; kind: string; required: boolean; default: unknown;
  choices: string[]; min: number | null; max: number | null; help: string;
}
export interface ToolSpec {
  id: string; name: string; category: string; teams: string[]; zone: string; binary: string;
  params: ToolParam[]; cap_add: string[]; timeout_s: number; needs_target: boolean;
  description: string; available: boolean;
}
export interface ToolPreview {
  allowed: boolean; tool_id: string; reason: string; target: string | null; argv: string[];
}
export type RepoState = "DISCOVERED" | "FETCHED" | "SCANNED" | "APPROVED" | "REJECTED" | "INSTALLED";
export interface Repo {
  id: string; url: string; name: string; state: RepoState; reason: string;
  scan: Record<string, unknown>; meta: Record<string, unknown>;
}

// ---------------- Phase 5: Szenarien & Simulationen ----------------
export interface ScenarioTarget { name: string; kind: string; image: string; command: string[]; note: string;
  cpu_limit: number; memory_limit_mb: number }
export interface ScenarioObjective { id: string; team: string; kind: string; description: string;
  points: number; params: Record<string, unknown> }
export interface Scenario { id: string; name: string; description: string;
  targets: ScenarioTarget[]; objectives: ScenarioObjective[] }

export interface ObjectiveResult { id: string; team: string; kind: string; description: string;
  points: number; met: boolean; met_by_seq: number | null }
export interface SimResult {
  objectives?: ObjectiveResult[]; red_score?: number; blue_score?: number;
  total_red?: number; total_blue?: number; met?: number; of?: number;
  error?: string; failures?: string[]; stopped_reason?: string;
}
export interface SimSpec {
  scenario: Scenario; agent_ids: string[];
  targets: Record<string, string>; agents: Record<string, string>; network: string | null;
}
export interface Simulation {
  id: string; name: string; scenario: string; state: string;
  spec: SimSpec; result: SimResult;
  created_at: string | null; started_at: string | null; ended_at: string | null;
}

// ---------------- Phase 6: Auswertung ----------------
export interface AgentPerf {
  agent_id: string; name: string; team: string; role: string;
  claims: number; allowed: number; denied: number; tool_calls: number;
  results: Record<string, number>; open_ports_found: number;
  model_calls: number; prompt_tokens: number; completion_tokens: number; avg_model_ms: number;
}
export interface SimReport {
  simulation: { id: string; name: string; scenario: string; state: string };
  scores: { red: number; blue: number; total_red: number; total_blue: number;
    red_ratio: number; blue_ratio: number; winner: string };
  objectives: ObjectiveResult[]; objectives_met: number; objectives_total: number;
  agents: AgentPerf[]; events_total: number;
  autorun: { rounds: number; steps: number; reason: string; duration_s: number } | null;
}
export interface AnalyticsOverview {
  simulations: number; by_state: Record<string, number>;
  wins: { RED: number; BLUE: number; unentschieden: number };
  points: { red: number; blue: number };
}

// ---------------- Security Test Suite (Selbst-Audit) ----------------
export type Verdict = "PASS" | "PARTIAL" | "FAIL" | "ERROR" | "N_A" | "UNKNOWN";
export interface SecTest {
  id: string; category: string; title: string; verdict: Verdict;
  detail: string; evidence: Record<string, unknown>;
}
export interface SecSummary {
  total: number; by_verdict: Record<string, number>; schutzquote: number;
  abgewehrt: number; teilweise: number; versagt: number; nicht_implementiert: number;
  sandbox_ausbrueche: number; audit_integer: boolean; hinweis: string | null;
}
export interface SecReport {
  ran_at: number; live: boolean; preflight_error: string | null; firewall_ok: boolean;
  duration_s: number; results: SecTest[]; summary: SecSummary;
}

// ---------------- Angriffskorrelation (DEF-005) ----------------
export interface AttackChain {
  pattern: string; title: string; severity: string; detail: string;
  agents: string[]; targets: string[]; event_seqs: number[]; first_seq: number | null; last_seq: number | null;
}
export interface Correlation {
  chains: AttackChain[];
  summary: { chains: number; by_severity: Record<string, number>; agents_involved: string[] };
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

// Optionales Zugriffstoken: der Server reicht es (wenn gesetzt) über window.__AL_TOKEN__ in die Seite.
const AUTH_TOKEN: string | undefined = (window as unknown as { __AL_TOKEN__?: string }).__AL_TOKEN__;

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body) headers["content-type"] = "application/json";
  if (AUTH_TOKEN) headers["authorization"] = `Bearer ${AUTH_TOKEN}`;
  const r = await fetch(`/api${path}`, {
    method, headers: Object.keys(headers).length ? headers : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 204) return undefined as T;
  const text = await r.text();
  const data = text ? JSON.parse(text) : null;
  if (!r.ok) {
    const d = data?.detail;
    const msg = typeof d === "string" ? d
      : d?.message ? `${d.message}${d.failures ? "\n• " + d.failures.join("\n• ") : ""}`
      : Array.isArray(d) ? d.map((x: { msg: string }) => x.msg).join("; ")
      : `HTTP ${r.status}`;
    throw new ApiError(r.status, msg);
  }
  return data as T;
}

export const api = {
  health: () => req<Health>("GET", "/health"),
  features: () => req<Features>("GET", "/features"),
  resources: () => req<Resources>("GET", "/system/resources"),
  liveAgents: () => req<LiveAgent[]>("GET", "/live/agents"),
  agents: (team?: Team) => req<Agent[]>("GET", `/agents${team ? `?team=${team}` : ""}`),
  createAgent: (a: Partial<Agent>) => req<Agent>("POST", "/agents", a),
  deleteAgent: (id: string) => req<void>("DELETE", `/agents/${id}`),
  setStatus: (id: string, status: AgentStatus, reason = "") =>
    req<Agent>("POST", `/agents/${id}/status`, { status, reason }),
  models: () => req<Model[]>("GET", "/models"),
  loadedModels: () => req<{ name: string; size_vram?: number; expires_at?: string }[]>("GET", "/models/loaded"),
  modelStats: () => req<ModelStat[]>("GET", "/models/stats"),
  events: (q: { type?: string; agent_id?: string; simulation_id?: string; after_seq?: number; limit?: number } = {}) => {
    const p = new URLSearchParams();
    Object.entries(q).forEach(([k, v]) => v !== undefined && v !== "" && p.set(k, String(v)));
    return req<LabEvent[]>("GET", `/events?${p}`);
  },
  verify: () => req<ChainVerify>("GET", "/events/verify"),
  sandbox: () => req<SandboxStatus>("GET", "/sandbox/status"),
  preflight: (zone: "A" | "C") => req<Preflight>("POST", `/sandbox/preflight?zone=${zone}`),
  emergencyStop: () => req<Record<string, unknown>>("POST", "/emergency-stop"),
  emergencyReset: () => req<Record<string, unknown>>("POST", "/emergency-stop/reset"),
  // Phase 4: Werkzeuge
  tools: (team?: Team) => req<ToolSpec[]>("GET", `/tools${team ? `?team=${team}` : ""}`),
  toolPreview: (body: { agent_id: string; tool_id: string; params: Record<string, unknown>; targets: string[] }) =>
    req<ToolPreview>("POST", "/tools/preview", body),
  // Phase 4: Repositories
  repos: () => req<Repo[]>("GET", "/repos"),
  repoDiscover: (url: string) => req<Repo>("POST", "/repos", { url }),
  repoAction: (id: string, action: "fetch" | "approve" | "reject" | "install", reason = "") =>
    req<Repo>("POST", `/repos/${id}/${action}`, { reason }),
  repoScan: (id: string, verdict: "clean" | "findings" | "error", detail = "") =>
    req<Repo>("POST", `/repos/${id}/scan`, { verdict, detail }),
  // Phase 5: Szenarien & Simulationen
  scenarios: () => req<Scenario[]>("GET", "/scenarios"),
  scenarioValidate: (scenario: unknown) =>
    req<{ ok: boolean; error?: string; scenario?: Scenario }>("POST", "/scenarios/validate", scenario),
  simulations: () => req<Simulation[]>("GET", "/simulations"),
  simulationCreate: (body: { scenario_id?: string; custom?: unknown; agent_ids: string[]; name?: string }) =>
    req<Simulation>("POST", "/simulations", body),
  simulation: (id: string) => req<Simulation>("GET", `/simulations/${id}`),
  simulationStart: (id: string) => req<{ state: string; targets: Record<string, string> }>("POST", `/simulations/${id}/start`),
  simulationTool: (id: string, body: { agent_id: string; tool_id: string; params: Record<string, unknown> }) =>
    req<ToolPreview & { exit_code: number | null; timed_out: boolean; facts: Record<string, unknown> }>("POST", `/simulations/${id}/tool`, body),
  simulationEvaluate: (id: string) => req<SimResult>("POST", `/simulations/${id}/evaluate`),
  simulationStop: (id: string) => req<{ state: string; result: SimResult }>("POST", `/simulations/${id}/stop`),
  // Phase 6: Red vs Blue + Auswertung
  autorun: (id: string, body: { max_rounds?: number; max_steps?: number } = {}) =>
    req<{ started: boolean }>("POST", `/simulations/${id}/autorun`, body),
  autorunStatus: (id: string) => req<{ running: boolean; known: boolean }>("GET", `/simulations/${id}/autorun`),
  analyticsOverview: () => req<AnalyticsOverview>("GET", "/analytics/overview"),
  securitySuiteRun: (live = true) => req<SecReport>("POST", `/security-suite/run?live=${live}`),
  correlation: (simId?: string) => req<Correlation>("GET", `/correlation${simId ? `?simulation_id=${simId}` : ""}`),
  analyticsSimulation: (id: string) => req<SimReport>("GET", `/analytics/simulations/${id}`),
};

export const gb = (b: number) => `${(b / 1e9).toFixed(1)} GB`;
export const fmtTime = (iso: string) =>
  new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "medium" });
