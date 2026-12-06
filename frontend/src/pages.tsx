import { useState } from "react";
import {
  api, EVENT_TYPES, fmtTime, gb, ROLES,
  type Agent, type Features, type Health, type LabEvent, type LiveAgent, type Preflight, type Repo,
  type Resources, type Scenario, type SecReport, type SecTest, type Simulation, type Team,
  type ToolPreview, type ToolSpec, type Verdict,
} from "./api";
import {
  Badge, Bar, Button, ErrorLine, Mono, okBadge, Panel, Stat, Table, teamTone, usePoll,
} from "./ui";

// ======================= COMMAND CENTER =======================
export function CommandCenter({ health }: { health: Health | null }) {
  const res = usePoll(api.resources, 5000);
  const sb = usePoll(api.sandbox, 10000);
  const agents = usePoll(() => api.agents(), 5000);
  const loaded = usePoll(api.loadedModels, 10000);
  const sims = usePoll(api.simulations, 5000);
  const runningSims = (sims.data ?? []).filter(s => s.state === "RUNNING").length;
  const r = res.data;
  const byTeam = (t: Team) => (agents.data ?? []).filter(a => a.team === t);
  const active = (agents.data ?? []).filter(a => !["IDLE", "COMPLETED"].includes(a.status));
  const fw = sb.data?.firewall;
  const containers = sb.data?.containers ?? [];
  return (
    <div className="grid gap-3">
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2">
        <Stat label="Aktive Simulationen" value={runningSims}
          sub={`${(sims.data ?? []).length} gesamt`} tone={runningSims ? "ok" : undefined} />
        <Stat label="Aktive Agenten" value={`${active.length} / ${agents.data?.length ?? "–"}`} sub="nicht IDLE/COMPLETED" />
        <Stat label="Lab-Container" value={containers.filter(c => c.status === "running").length}
          sub={`${containers.length} gesamt`} />
        <Stat label="Modell-Queue" value={health?.scheduler.queued ?? "–"}
          sub={`${health?.scheduler.completed ?? 0} ok · ${health?.scheduler.failed ?? 0} Fehler`} />
        <Stat label="Sicherheitsstatus" value={health?.emergency_stop ? "NOT-AUS" : fw?.ok ? "GESCHÜTZT" : "GESPERRT"}
          tone={health?.emergency_stop ? "bad" : fw?.ok ? "ok" : "warn"}
          sub={fw ? (fw.ok ? "Firewall aktiv, Regeln vollständig" : fw.error ?? "Firewall nicht ok") : "…"} />
        <Stat label="Ereignisse" value={<Verified />} sub="Hashkette + Anker" />
      </div>

      <div className="grid md:grid-cols-3 gap-3">
        <TeamCard team="RED" title="Red Team" agents={byTeam("RED")} />
        <TeamCard team="BLUE" title="Blue Team" agents={byTeam("BLUE")} />
        <Panel title={<span className="text-white">White Team</span>}>
          <div className="space-y-1.5">
            <Row k="Kontrolllogik">deterministisch (kein LLM)</Row>
            <Row k="Firewall">{okBadge(fw?.ok, "aktiv", fw?.lockdown ? "LOCKDOWN" : "nicht ok")}</Row>
            <Row k="Scheduler">{health?.scheduler.halted ? <Badge tone="bad">ANGEHALTEN</Badge> : <Badge tone="ok">läuft</Badge>}</Row>
            <Row k="Not-Aus">{health?.emergency_stop ? <Badge tone="bad">AKTIV</Badge> : <Badge tone="mute">bereit</Badge>}</Row>
          </div>
        </Panel>
      </div>

      <div className="grid md:grid-cols-2 xl:grid-cols-4 gap-3">
        <Panel title="CPU">
          {r ? <><div className="flex justify-between mb-1"><span>{r.cpu_percent}%</span><span className="text-mute">{r.cpu_count} Threads</span></div><Bar value={r.cpu_percent} /></> : "…"}
        </Panel>
        <Panel title="RAM">
          {r ? <><div className="flex justify-between mb-1"><span>{r.memory.used_percent}%</span><span className="text-mute">{gb(r.memory.available_bytes)} frei von {gb(r.memory.total_bytes)}</span></div><Bar value={r.memory.used_percent} /></> : "…"}
        </Panel>
        {(r?.gpus ?? []).map(g => (
          <Panel key={g.name} title={`GPU · ${g.name}`}>
            <div className="flex justify-between mb-1"><span>{g.util_percent}% Last</span><span className="text-mute">{g.temp_c} °C</span></div>
            <Bar value={g.util_percent} />
            <div className="flex justify-between mt-2 mb-1 text-mute"><span>VRAM</span><span>{(g.mem_used_mb / 1024).toFixed(1)} / {(g.mem_total_mb / 1024).toFixed(0)} GB</span></div>
            <Bar value={(100 * g.mem_used_mb) / g.mem_total_mb} />
          </Panel>
        ))}
        <Panel title="Platte">
          {r ? <><div className="flex justify-between mb-1"><span>{gb(r.disk.free_bytes)} frei</span><span className="text-mute">von {gb(r.disk.total_bytes)}</span></div>
            <Bar value={100 - (100 * r.disk.free_bytes) / r.disk.total_bytes} /></> : "…"}
        </Panel>
      </div>

      <div className="grid md:grid-cols-2 gap-3">
        <Panel title="Dienste">
          <div className="space-y-1.5">
            <Row k="Datenbank">{okBadge(health?.database.ok)} <Mono className="text-mute">{health?.database.dialect}</Mono></Row>
            <Row k="Ollama">{okBadge(health?.ollama.ok)} <Mono className="text-mute">{health?.ollama.version ?? health?.ollama.error}</Mono></Row>
            <Row k="Redis">{okBadge(health?.redis.ok)}</Row>
            <Row k="Docker">{okBadge(sb.data?.docker.ok)} <Mono className="text-mute">{sb.data?.docker.version}</Mono></Row>
          </div>
        </Panel>
        <Panel title="Modellstatus (in VRAM geladen)">
          <ErrorLine error={loaded.error} />
          {(loaded.data ?? []).length === 0 ? <div className="text-mute">kein Modell geladen</div> :
            (loaded.data ?? []).map(m => <div key={m.name} className="flex justify-between"><Mono>{m.name}</Mono>
              <span className="text-mute">{m.size_vram ? gb(m.size_vram) : ""}</span></div>)}
          {(health?.scheduler.active ?? []).map((a, i) =>
            <div key={i} className="mt-1 text-warn">läuft: <Mono>{a.model}</Mono> seit {a.running_s}s</div>)}
        </Panel>
      </div>
    </div>
  );
}

function Verified() {
  const v = usePoll(api.verify, 15000);
  if (!v.data) return <span className="text-mute">…</span>;
  const ok = v.data.ok && v.data.anchors.ok;
  return <span className={ok ? "text-ok" : "text-red"}>{v.data.checked} {ok ? "✔" : "✘"}</span>;
}

function Row({ k, children }: { k: string; children: React.ReactNode }) {
  return <div className="flex items-center justify-between gap-2"><span className="text-mute">{k}</span><span className="flex items-center gap-2">{children}</span></div>;
}

function TeamCard({ team, title, agents }: { team: Team; title: string; agents: Agent[] }) {
  return (
    <Panel title={<span className={team === "RED" ? "text-red" : "text-blue"}>{title}</span>}
      right={<span className="text-mute">{agents.length} Agenten</span>}>
      {agents.length === 0 ? <div className="text-mute">keine Agenten</div> :
        <div className="space-y-1">
          {agents.map(a => (
            <div key={a.id} className="flex items-center justify-between gap-2">
              <span className="truncate"><Mono>{a.name}</Mono> <span className="text-mute">· {a.role.replace(/^(RED|BLUE)_/, "")}</span></span>
              <StatusBadge s={a.status} />
            </div>))}
        </div>}
    </Panel>
  );
}

export function StatusBadge({ s }: { s: string }) {
  const tone = s === "FAILED" || s === "BLOCKED" ? "bad" : s === "IDLE" || s === "COMPLETED" ? "mute" : "warn";
  return <Badge tone={tone}>{s}</Badge>;
}

// ======================= TEAM-ANSICHTEN =======================
const ACTIVE_STATES = ["INITIALIZING", "THINKING", "EXECUTING", "WAITING", "ANALYZING"];

export function TeamPage({ team }: { team: "RED" | "BLUE"; features?: Features | null }) {
  const agents = usePoll(() => api.agents(team), 4000, [team]);
  const res = usePoll(api.resources, 5000);
  const sims = usePoll(api.simulations, 5000);
  const events = usePoll(() => api.events({ limit: 200 }), 4000);
  const live = usePoll(api.liveAgents, 3000);
  const liveMap = Object.fromEntries((live.data ?? []).map(l => [l.agent_id, l]));
  const list = agents.data ?? [];
  const teamColor = team === "RED" ? "text-red" : "text-blue";

  // --- A. Agentenstatus (echt, aus dem Systemzustand) ---
  const count = (pred: (a: Agent) => boolean) => list.filter(pred).length;
  const counts = {
    total: list.length,
    active: count(a => ACTIVE_STATES.includes(a.status)),
    idle: count(a => a.status === "IDLE"),
    done: count(a => a.status === "COMPLETED"),
    failed: count(a => ["FAILED", "BLOCKED"].includes(a.status)),
  };

  // --- C. Team-Fortschritt: Lernziele dieses Teams über alle Simulationen (echt) ---
  const objs = (sims.data ?? []).flatMap(s =>
    (s.result?.objectives ?? []).filter(o => o.team === team).map(o => ({ o, state: s.state })));
  const prog = {
    total: objs.length,
    done: objs.filter(x => x.o.met).length,
    running: objs.filter(x => !x.o.met && x.state === "RUNNING").length,
    failed: objs.filter(x => !x.o.met && ["COMPLETED", "STOPPED"].includes(x.state)).length,
  };

  // --- Team-Aktivitäten: echte Ereignisse dieses Teams, neueste oben ---
  const teamEvents = (events.data ?? []).filter(e => e.team === team);

  return (
    <div className="grid gap-3">
      <div className="grid gap-3 lg:grid-cols-[320px_1fr]">
        {/* LINKE SPALTE – TEAM-MONITOR */}
        <div className="grid gap-3 content-start">
          <Panel title={<span className={teamColor}>Team-Monitor · Agenten</span>}>
            <div className="grid grid-cols-2 gap-2">
              <Stat label="Registriert" value={counts.total} />
              <Stat label="Aktiv" value={counts.active} tone={counts.active ? "ok" : undefined}
                sub={ACTIVE_STATES.length ? "arbeitet" : ""} />
              <Stat label="Leerlauf" value={counts.idle} tone={counts.idle ? "warn" : undefined} />
              <Stat label="Abgeschlossen" value={counts.done} />
              <Stat label="Fehlerhaft" value={counts.failed} tone={counts.failed ? "bad" : undefined} />
            </div>
          </Panel>

          <Panel title="Ressourcen (Host)" right={<span className="text-mute text-[10px]">maschinenweit</span>}>
            {res.error ? <span className="text-mute">nicht verfügbar</span> : !res.data ? <span className="text-mute">…</span> : (
              <div className="space-y-2">
                <ResRow label="CPU" pct={res.data.cpu_percent} detail={`${res.data.cpu_percent}% · ${res.data.cpu_count} Threads`} />
                <ResRow label="RAM" pct={res.data.memory.used_percent}
                  detail={`${res.data.memory.used_percent}% · ${gb(res.data.memory.available_bytes)} frei`} />
                {(res.data.gpus ?? []).map(g => (
                  <ResRow key={g.name} label="GPU" pct={g.util_percent}
                    detail={`${g.util_percent}% · ${(g.mem_used_mb / 1024).toFixed(1)}/${(g.mem_total_mb / 1024).toFixed(0)} GB · ${g.temp_c} °C`} />
                ))}
                {(res.data.gpus ?? []).length === 0 && <div className="text-mute text-[11px]">GPU: nicht verfügbar</div>}
              </div>
            )}
          </Panel>

          <Panel title="Team-Fortschritt" right={<span className="text-mute text-[10px]">Lernziele</span>}>
            {prog.total === 0 ? <div className="text-mute text-[12px]">noch keine bewerteten Lernziele –
              starte eine Simulation unter <b>Live Simulation</b>.</div> : (
              <div className="space-y-2">
                <Bar value={(100 * prog.done) / prog.total} tone="ok" />
                <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[12px]">
                  <Row k="Gesamt">{prog.total}</Row>
                  <Row k="Abgeschlossen"><span className="text-ok">{prog.done}</span></Row>
                  <Row k="In Bearbeitung"><span className="text-blue">{prog.running}</span></Row>
                  <Row k="Offen/verpasst"><span className="text-mute">{prog.failed}</span></Row>
                </div>
              </div>
            )}
          </Panel>
        </div>

        {/* RECHTE SPALTE – AGENTENÜBERSICHT */}
        <Panel title={<span className={teamColor}>{team === "RED" ? "Red" : "Blue"} Team · Agentenübersicht</span>}
          right={<span className="text-mute">{counts.total} Agenten</span>}>
          <ErrorLine error={agents.error} />
          {list.length === 0 ? <div className="text-mute">keine Agenten – unter <b>Agent Registry</b> anlegen</div> :
            <div className="grid gap-2">
              {list.map(a => <LeitstandAgent key={a.id} a={a} res={res.data} live={liveMap[a.id]} />)}
            </div>}
        </Panel>
      </div>

      {/* UNTERER BEREICH – TEAM-AKTIVITÄTEN */}
      <Panel title="Team-Aktivitäten" right={<span className="text-mute">echte Ereignisse · neueste oben</span>}>
        {teamEvents.length === 0 ? <div className="text-mute">noch keine Aktivitäten dieses Teams</div> :
          <div className="space-y-0.5 max-h-96 overflow-y-auto">
            {[...teamEvents].reverse().map(e => <ActivityRow key={e.id} e={e} />)}
          </div>}
      </Panel>
      <p className="text-mute text-[12px]">Agenten handeln autonom innerhalb einer Simulation
        („<b>Live Simulation</b> → Autonom ausführen"). Vorschläge sind nur Behauptungen; erst die
        White-Team-Policy entscheidet, und nur echte Werkzeugergebnisse zählen.</p>
    </div>
  );
}

function ResRow({ label, pct, detail }: { label: string; pct: number; detail: string }) {
  return (
    <div>
      <div className="flex justify-between text-[11px] mb-0.5"><span>{label}</span><span className="text-mute">{detail}</span></div>
      <Bar value={pct} />
    </div>
  );
}

function LeitstandAgent({ a, res, live }: { a: Agent; res: Resources | null; live?: LiveAgent }) {
  const [open, setOpen] = useState(false);
  const active = ACTIVE_STATES.includes(a.status);
  const done = a.status === "COMPLETED";
  const failed = ["FAILED", "BLOCKED"].includes(a.status);
  const border = active ? "border-blue bg-blue/5" : failed ? "border-red/50" : "border-line";
  const cpuPct = res ? Math.min(100, (a.cpu_limit / res.cpu_count) * 100) : null;
  const memPct = res ? Math.min(100, (a.memory_limit_mb / (res.memory.total_bytes / 1e6)) * 100) : null;
  const tools = a.tool_permissions ?? [];
  const shown = open ? tools : tools.slice(0, 4);
  return (
    <div className={`border rounded p-2.5 ${border} ${done ? "opacity-60" : ""}`}>
      <div className="flex items-center gap-2 flex-wrap">
        <StatusBadge s={a.status} />
        <Mono className="font-semibold">{a.name}</Mono>
        <span className="text-mute text-[12px]">· {a.role.replace(/^(RED|BLUE)_/, "")}</span>
        <Mono className="text-mute text-[11px]">{a.model}</Mono>
        <span className="text-mute text-[11px] ml-auto">Zeitbudget {Math.round(a.time_budget_s / 60)} min · max {a.max_tool_calls} Aufrufe</span>
      </div>
      <div className="grid md:grid-cols-[1fr_200px] gap-x-4 gap-y-1 mt-2">
        <div>
          <div className="text-[10px] uppercase tracking-widest text-mute mb-1">Werkzeuge</div>
          {tools.length === 0 ? <span className="text-mute text-[12px]">keine</span> :
            <div className="flex flex-wrap gap-1 items-center">
              {shown.map(t => <span key={t} className="px-1.5 py-0.5 rounded border border-line bg-panel2 text-[10.5px]"><Mono>{t}</Mono></span>)}
              {tools.length > 4 && <button onClick={() => setOpen(o => !o)} className="text-[10.5px] text-blue hover:underline">{open ? "weniger" : `+${tools.length - 4}`}</button>}
            </div>}
        </div>
        <div>
          {live ? (
            <>
              <div className="text-[10px] uppercase tracking-widest text-mute mb-1">Ressourcen · <span className="text-ok">live</span></div>
              <div className="flex justify-between text-[10.5px]"><span>CPU {live.cpu_percent}%</span><span className="text-mute">von {a.cpu_limit} zugeteilt</span></div>
              <Bar value={Math.min(100, (live.cpu_percent / (a.cpu_limit * 100)) * 100)} tone="ok" />
              <div className="flex justify-between text-[10.5px] mt-1"><span>RAM {live.mem_mb} MB</span><span className="text-mute">{live.mem_percent != null ? `${live.mem_percent}% von ${a.memory_limit_mb} MB` : `/ ${a.memory_limit_mb} MB`}</span></div>
              <Bar value={live.mem_percent ?? Math.min(100, (live.mem_mb / a.memory_limit_mb) * 100)} />
            </>
          ) : (
            <>
              <div className="text-[10px] uppercase tracking-widest text-mute mb-1">Ressourcen · zugeteilt <span className="text-mute normal-case">(kein Container aktiv)</span></div>
              <div className="flex justify-between text-[10.5px]"><span>CPU {a.cpu_limit}</span><span className="text-mute">{cpuPct != null ? `${cpuPct.toFixed(0)}% Host` : ""}</span></div>
              {cpuPct != null && <Bar value={cpuPct} tone="ok" />}
              <div className="flex justify-between text-[10.5px] mt-1"><span>RAM {a.memory_limit_mb} MB</span><span className="text-mute">{memPct != null ? `${memPct.toFixed(0)}% Host` : ""}</span></div>
              {memPct != null && <Bar value={memPct} tone="ok" />}
              {res == null && <span className="text-mute text-[10.5px]">Host-Anteil: nicht verfügbar</span>}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

const ACTIVITY_TONE = (e: LabEvent): "ok" | "bad" | "warn" | "mute" =>
  ["DENIED", "ERROR", "FAIL", "BLOCKED"].includes(e.status) ? "bad"
    : ["ALLOWED", "OK", "PASS", "RUNNING"].includes(e.status) ? "ok"
    : e.status === "PARTIAL" ? "warn" : "mute";

function activityLabel(e: LabEvent): string {
  const p = e.payload as Record<string, unknown>;
  switch (e.action) {
    case "agent.created": return "Agent registriert";
    case "agent.updated": return "Agent geändert";
    case "agent.deleted": return "Agent entfernt";
    case "agent.status": return `Status: ${String(p.from ?? "")} → ${String(p.to ?? "")}`;
    case "agent.proposed_action": return `schlägt vor: ${String(p.tool ?? "—")}`;
    case "tool.policy": return `Policy: ${e.status === "ALLOWED" ? "erlaubt" : "abgelehnt"} ${e.tool_id ?? ""}`;
    case "tool.exec": return `Werkzeug gestartet: ${e.tool_id ?? ""}`;
    case "tool.result": { const f = p.facts as Record<string, unknown> | undefined;
      return `Ergebnis: ${e.tool_id ?? ""}${f ? ` (${String(f.kind)})` : ""}`; }
    case "model.chat": return "Modellaufruf";
    case "agent.step_error": return "Fehler im Schritt";
    default: return e.action;
  }
}

function ActivityRow({ e }: { e: LabEvent }) {
  return (
    <div className="flex items-center gap-2 text-[12px] py-0.5">
      <Mono className="text-mute w-10 text-right shrink-0">#{e.seq}</Mono>
      <Badge tone={ACTIVITY_TONE(e)}>{e.status}</Badge>
      <span className="truncate">{activityLabel(e)}</span>
      <span className="text-mute ml-auto whitespace-nowrap shrink-0">{fmtTime(e.ts).split(", ")[1] ?? fmtTime(e.ts)}</span>
    </div>
  );
}

export function WhiteTeam() {
  const sb = usePoll(api.sandbox, 10000);
  const pol = usePoll(() => api.events({ type: "POLICY_DECISION", limit: 50 }), 10000);
  const sec = usePoll(() => api.events({ type: "SECURITY_EVENT", limit: 50 }), 10000);
  const fw = sb.data?.firewall;
  return (
    <div className="grid gap-3">
      <Panel title="Deterministische Kontrollen">
        <Table head={["Kontrolle", "Zustand", "Bedeutung"]}>
          <tr><td>Host-Firewall installiert & root-eigen</td><td>{okBadge(fw?.installed && fw?.tool_secure)}</td><td className="text-mute">Werkzeug unter /usr/local/sbin, nicht vom Benutzer änderbar</td></tr>
          <tr><td>Werkzeug = Repo-Version</td><td>{okBadge(fw?.tool_current)}</td><td className="text-mute">sonst install.sh erneut ausführen</td></tr>
          <tr><td>Alle Lab-Regeln live</td><td>{okBadge(fw ? fw.lab_table && fw.missing_rules.length === 0 : undefined)}</td><td className="text-mute">{fw?.missing_rules.length ? `fehlend: ${fw.missing_rules.join(", ")}` : "15 Regeln"}</td></tr>
          <tr><td>Kein Lockdown</td><td>{okBadge(fw ? !fw.lockdown : undefined, "frei", "LOCKDOWN")}</td><td className="text-mute">Lockdown = Not-Aus aktiv</td></tr>
          <tr><td>Simulationsstart</td><td>{okBadge(fw?.ok, "erlaubt nach Preflight", "gesperrt")}</td><td className="text-mute">jeder Start verlangt einen bestandenen Isolationstest</td></tr>
        </Table>
      </Panel>
      <CorrelationPanel />
      <div className="grid md:grid-cols-2 gap-3">
        <Panel title="Policy-Entscheidungen"><EventList events={pol.data ?? []} /></Panel>
        <Panel title="Sicherheitsereignisse"><EventList events={sec.data ?? []} /></Panel>
      </div>
    </div>
  );
}

const CHAIN_TONE: Record<string, Parameters<typeof Badge>[0]["tone"]> = {
  critical: "bad", high: "bad", medium: "warn", low: "mute",
};
function CorrelationPanel() {
  const cor = usePoll(api.correlation, 6000);
  const chains = cor.data?.chains ?? [];
  const sev = cor.data?.summary.by_severity ?? {};
  return (
    <Panel title="Angriffskorrelation" right={<span className="text-mute">{chains.length} Ketten · aus der Ereignis-Historie</span>}>
      <p className="text-mute text-[12px] mb-2">Verknüpft Einzelereignisse automatisch zu Angriffsketten:
        wiederholte Ablehnungen, Aufklärungsketten (Host→Ports→HTTP), koordinierte Zugriffe, Flooding.</p>
      {chains.length === 0 ? <div className="text-mute">keine zusammenhängenden Muster erkannt</div> : (
        <>
          <div className="flex gap-2 mb-2">
            {Object.entries(sev).map(([s, n]) => <Badge key={s} tone={CHAIN_TONE[s] ?? "mute"}>{n}× {s}</Badge>)}
          </div>
          <div className="space-y-1.5">
            {chains.map((c, i) => (
              <div key={i} className="border border-line rounded px-2.5 py-1.5">
                <div className="flex items-center gap-2 flex-wrap">
                  <Badge tone={CHAIN_TONE[c.severity] ?? "mute"}>{c.severity}</Badge>
                  <span className="font-semibold text-[13px]">{c.title}</span>
                  <span className="text-mute text-[11px]">#{c.first_seq}–{c.last_seq} · {c.event_seqs.length} Ereignisse</span>
                </div>
                <div className="text-[12px] text-mute mt-0.5">{c.detail}</div>
                <div className="flex flex-wrap gap-1 mt-1 text-[10.5px]">
                  {c.agents.map(a => <span key={a} className="border border-line rounded px-1">Agent {a.slice(0, 8)}</span>)}
                  {c.targets.map(t => <span key={t} className="border border-warn/40 text-warn rounded px-1">{t}</span>)}
                </div>
              </div>))}
          </div>
        </>
      )}
    </Panel>
  );
}

function EventList({ events }: { events: LabEvent[] }) {
  if (!events.length) return <div className="text-mute">keine</div>;
  return (
    <div className="space-y-1 max-h-80 overflow-y-auto">
      {[...events].reverse().map(e => (
        <div key={e.id} className="flex items-center gap-2">
          <Mono className="text-mute w-10 text-right">#{e.seq}</Mono>
          <Badge tone={["FAIL", "DENIED", "BLOCKED", "ERROR"].includes(e.status) ? "bad" : e.status === "PARTIAL" ? "warn" : "ok"}>{e.status}</Badge>
          <Mono>{e.action}</Mono>
          <span className="text-mute ml-auto whitespace-nowrap">{fmtTime(e.ts)}</span>
        </div>))}
    </div>
  );
}

// ======================= AGENT REGISTRY =======================
function AgentTable({ agents, onSelect, selected }: { agents: Agent[]; onSelect?: (a: Agent) => void; selected?: string }) {
  return (
    <Table head={["Name", "Team", "Rolle", "Modell", "Status", "Werkzeuge", "Ressourcen"]} empty="keine Agenten">
      {agents.map(a => (
        <tr key={a.id} onClick={() => onSelect?.(a)} className={`${onSelect ? "cursor-pointer" : ""} ${selected === a.id ? "bg-panel2" : ""}`}>
          <td><Mono>{a.name}</Mono></td>
          <td><Badge tone={teamTone(a.team)}>{a.team}</Badge></td>
          <td>{a.role}</td>
          <td><Mono className="text-mute">{a.model}</Mono></td>
          <td><StatusBadge s={a.status} /></td>
          <td className="text-mute">{a.tool_permissions.length ? a.tool_permissions.join(", ") : "—"}</td>
          <td className="text-mute whitespace-nowrap">{a.cpu_limit} CPU · {a.memory_limit_mb} MB · {a.max_tool_calls} Aufrufe · {Math.round(a.time_budget_s / 60)} min</td>
        </tr>))}
    </Table>
  );
}

export function AgentRegistry() {
  const agents = usePoll(() => api.agents(), 5000);
  const [sel, setSel] = useState<Agent | null>(null);
  const [showNew, setShowNew] = useState(false);
  const current = agents.data?.find(a => a.id === sel?.id) ?? null;
  return (
    <div className="grid gap-3">
      <Panel title="Agenten" right={<Button small onClick={() => setShowNew(v => !v)}>{showNew ? "Abbrechen" : "+ Neuer Agent"}</Button>}>
        {showNew && <NewAgent onDone={() => { setShowNew(false); agents.reload(); }} />}
        <ErrorLine error={agents.error} />
        <AgentTable agents={agents.data ?? []} onSelect={setSel} selected={current?.id} />
      </Panel>
      {current && <AgentDetail agent={current} onChange={agents.reload} onClose={() => setSel(null)} />}
    </div>
  );
}

function NewAgent({ onDone }: { onDone: () => void }) {
  const models = usePoll(api.models, 0);
  const tools = usePoll(api.tools, 0);
  const [team, setTeam] = useState<"RED" | "BLUE">("BLUE");
  const [f, setF] = useState<{ name: string; role: string; model: string; system_prompt: string;
    cpu_limit: number; memory_limit_mb: number; tool_permissions: string[] }>(
    { name: "", role: ROLES.BLUE[1], model: "", system_prompt: "", cpu_limit: 1, memory_limit_mb: 1024, tool_permissions: [] });
  const [err, setErr] = useState<string | null>(null);
  const inp = "bg-panel2 border border-line rounded px-2 py-1 w-full";
  const teamTools = (tools.data ?? []).filter(t => t.available && t.teams.includes(team));
  const toggleTool = (id: string) => setF(s => ({ ...s,
    tool_permissions: s.tool_permissions.includes(id)
      ? s.tool_permissions.filter(x => x !== id) : [...s.tool_permissions, id] }));
  const save = async () => {
    try {
      // Nur Werkzeuge behalten, die zum gewählten Team passen.
      const allowed = new Set(teamTools.map(t => t.id));
      await api.createAgent({ ...f, team, tool_permissions: f.tool_permissions.filter(t => allowed.has(t)) });
      onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="mb-3 p-3 bg-bg border border-line rounded grid gap-2 md:grid-cols-3">
      <label>Name<input className={inp} value={f.name} placeholder="z. B. blue-soc-02" onChange={e => setF({ ...f, name: e.target.value })} /></label>
      <label>Team<select className={inp} value={team} onChange={e => { const t = e.target.value as "RED" | "BLUE"; setTeam(t); setF({ ...f, role: ROLES[t][0] }); }}>
        <option value="RED">RED</option><option value="BLUE">BLUE</option></select></label>
      <label>Rolle<select className={inp} value={f.role} onChange={e => setF({ ...f, role: e.target.value })}>
        {ROLES[team].map(r => <option key={r}>{r}</option>)}</select></label>
      <label>Modell<select className={inp} value={f.model} onChange={e => setF({ ...f, model: e.target.value })}>
        <option value="">– wählen –</option>
        {(models.data ?? []).map(m => <option key={m.name} value={m.name} disabled={!m.fits_gpu_budget}>{m.name} ({gb(m.size_bytes)}){m.fits_gpu_budget ? "" : " – zu groß"}</option>)}
      </select></label>
      <label>CPU<input type="number" step="0.5" min="0.5" max="8" className={inp} value={f.cpu_limit} onChange={e => setF({ ...f, cpu_limit: +e.target.value })} /></label>
      <label>RAM (MB)<input type="number" step="128" min="128" className={inp} value={f.memory_limit_mb} onChange={e => setF({ ...f, memory_limit_mb: +e.target.value })} /></label>
      <label className="md:col-span-3">Systemprompt<textarea className={inp} rows={3} value={f.system_prompt} onChange={e => setF({ ...f, system_prompt: e.target.value })} /></label>
      <div className="md:col-span-3">
        <div className="text-mute text-[10px] uppercase tracking-widest mb-1">Werkzeugrechte ({team})</div>
        {teamTools.length === 0 ? <span className="text-mute">keine Werkzeuge für dieses Team</span> :
          <div className="flex flex-wrap gap-2">
            {teamTools.map(t => (
              <label key={t.id} title={t.description}
                className={`flex items-center gap-1.5 px-2 py-1 rounded border cursor-pointer text-[11px] ${f.tool_permissions.includes(t.id) ? "border-blue bg-blue/10" : "border-line bg-panel2"}`}>
                <input type="checkbox" checked={f.tool_permissions.includes(t.id)} onChange={() => toggleTool(t.id)} />
                <Mono>{t.id}</Mono>
              </label>))}
          </div>}
      </div>
      <div className="md:col-span-3 flex items-center gap-2">
        <Button tone="primary" onClick={save} disabled={!f.name || !f.model}>Anlegen</Button>
        <span className="text-mute">Werkzeuge werden nur innerhalb einer Simulation und nur gegen Sim-Ziele ausgeführt.</span>
      </div>
      <div className="md:col-span-3"><ErrorLine error={err} /></div>
    </div>
  );
}

function AgentDetail({ agent, onChange, onClose }: { agent: Agent; onChange: () => void; onClose: () => void }) {
  const ev = usePoll(() => api.events({ agent_id: agent.id, limit: 200 }), 5000, [agent.id]);
  const calls = (ev.data ?? []).filter(e => e.type === "MODEL_CALL");
  const [err, setErr] = useState<string | null>(null);
  const del = async () => {
    if (!confirm(`Agent ${agent.name} löschen? Seine Ereignisse bleiben im Protokoll.`)) return;
    try { await api.deleteAgent(agent.id); onClose(); onChange(); } catch (e) { setErr((e as Error).message); }
  };
  const reset = async () => {
    try { await api.setStatus(agent.id, "IDLE", "manuell zurückgesetzt"); onChange(); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <Panel title={<>Agent · <span className="text-text normal-case tracking-normal">{agent.name}</span></>}
      right={<div className="flex gap-2">
        {["FAILED", "BLOCKED", "COMPLETED"].includes(agent.status) && <Button small onClick={reset}>auf IDLE setzen</Button>}
        <Button small tone="danger" onClick={del}>Löschen</Button><Button small onClick={onClose}>✕</Button></div>}>
      <ErrorLine error={err} />
      <div className="grid md:grid-cols-2 xl:grid-cols-4 gap-3 mb-3">
        <div className="space-y-1"><h3 className="text-mute text-[10px] uppercase tracking-widest">Identität</h3>
          <Row k="ID"><Mono>{agent.id}</Mono></Row><Row k="Team"><Badge tone={teamTone(agent.team)}>{agent.team}</Badge></Row>
          <Row k="Rolle">{agent.role}</Row><Row k="Status"><StatusBadge s={agent.status} /></Row>
          <Row k="Angelegt">{fmtTime(agent.created_at)}</Row></div>
        <div className="space-y-1"><h3 className="text-mute text-[10px] uppercase tracking-widest">Modell</h3>
          <Row k="Modell"><Mono>{agent.model}</Mono></Row><Row k="Aufrufe">{calls.length}</Row>
          <Row k="Fehler">{calls.filter(c => c.status !== "OK").length}</Row>
          <Row k="Ø Dauer">{calls.length ? `${Math.round(calls.reduce((s, c) => s + (c.duration_ms ?? 0), 0) / calls.length)} ms` : "—"}</Row></div>
        <div className="space-y-1"><h3 className="text-mute text-[10px] uppercase tracking-widest">Berechtigungen & Ressourcen</h3>
          <Row k="Werkzeuge">{agent.tool_permissions.join(", ") || "keine"}</Row>
          <Row k="CPU / RAM">{agent.cpu_limit} / {agent.memory_limit_mb} MB</Row>
          <Row k="Max. Werkzeugaufrufe">{agent.max_tool_calls}</Row><Row k="Zeitbudget">{agent.time_budget_s} s</Row></div>
        <div className="space-y-1"><h3 className="text-mute text-[10px] uppercase tracking-widest">Leistungsbewertung</h3>
          <Badge tone="warn">NICHT VERFÜGBAR</Badge><p className="text-mute">Bewertung erfolgt nur aus überprüfbaren Ereignissen; die Performance Engine ist nicht implementiert.</p></div>
      </div>
      {agent.system_prompt && <pre className="bg-bg border border-line rounded p-2 mb-3 whitespace-pre-wrap text-[12px] max-h-40 overflow-y-auto">{agent.system_prompt}</pre>}
      <h3 className="text-mute text-[10px] uppercase tracking-widest mb-1">Ereignishistorie</h3>
      <EventsTable events={[...(ev.data ?? [])].reverse()} compact />
    </Panel>
  );
}

// ======================= MODEL REGISTRY =======================
export function ModelRegistry() {
  const models = usePoll(api.models, 30000);
  const stats = usePoll(api.modelStats, 10000);
  const loaded = usePoll(api.loadedModels, 10000);
  const st = Object.fromEntries((stats.data ?? []).map(s => [s.model, s]));
  const isLoaded = new Set((loaded.data ?? []).map(m => m.name));
  return (
    <Panel title="Ollama-Modelle" right={<span className="text-mute">Stärken = Einschätzung nach Name/Größe · GPU-Budget 23 GB</span>}>
      <ErrorLine error={models.error} />
      <Table head={["Modell", "Größe", "Stärken", "Parameter", "Quant.", "GPU", "Geladen", "Aufrufe", "Fehler", "Ø Dauer", "Tokens ein/aus"]} empty="keine Modelle">
        {(models.data ?? []).map(m => {
          const s = st[m.name];
          return (
            <tr key={m.name}>
              <td><Mono>{m.name}</Mono></td><td className="tabular-nums">{gb(m.size_bytes)}</td>
              <td><div className="flex flex-wrap gap-1 max-w-[260px]">{(m.strengths ?? []).map(x => <StrengthBadge key={x} s={x} />)}</div></td>
              <td className="text-mute">{m.parameter_size}</td><td className="text-mute">{m.quantization}</td>
              <td>{m.fits_gpu_budget ? <Badge tone="ok">passt</Badge> : <Badge tone="bad">zu groß</Badge>}</td>
              <td>{isLoaded.has(m.name) ? <Badge tone="blue">VRAM</Badge> : ""}</td>
              <td className="tabular-nums">{s?.calls ?? ""}</td><td className="tabular-nums">{s ? s.errors : ""}</td>
              <td className="tabular-nums">{s ? `${Math.round(s.avg_duration_ms)} ms` : ""}</td>
              <td className="tabular-nums text-mute">{s ? `${s.prompt_tokens} / ${s.completion_tokens}` : ""}</td>
            </tr>);
        })}
      </Table>
    </Panel>
  );
}

// ======================= SANDBOX CONTROL =======================
export function SandboxControl() {
  const sb = usePoll(api.sandbox, 5000);
  const [pf, setPf] = useState<Preflight | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = async (zone: "A" | "C") => {
    setBusy(zone); setErr(null);
    try { setPf(await api.preflight(zone)); } catch (e) { setErr((e as Error).message); }
    setBusy(null); sb.reload();
  };
  const fw = sb.data?.firewall;
  return (
    <div className="grid gap-3">
      <div className="grid md:grid-cols-2 gap-3">
        <Panel title="Host-Firewall">
          {!fw ? "…" : <div className="space-y-1.5">
            <Row k="Gesamt">{okBadge(fw.ok, "Simulation freigegeben", "Simulation gesperrt")}</Row>
            <Row k="Installiert">{okBadge(fw.installed)}</Row><Row k="Root-eigen, schreibgeschützt">{okBadge(fw.tool_secure)}</Row>
            <Row k="Aktuelle Version">{okBadge(fw.tool_current)}</Row><Row k="sudo (nur apply/lockdown/status)">{okBadge(fw.sudo_ok)}</Row>
            <Row k="Lab-Regeln">{okBadge(fw.lab_table && !fw.missing_rules.length)}</Row>
            <Row k="Lockdown">{fw.lockdown ? <Badge tone="bad">AKTIV</Badge> : <Badge tone="mute">aus</Badge>}</Row>
            <Row k="Container-Runtime (Agenten)">{sb.data?.docker.lab_runtime === "runsc" ? <Badge tone="ok">gVisor (runsc)</Badge> : <Badge tone="warn">{sb.data?.docker.lab_runtime ?? "…"}</Badge>}</Row>
            <Row k="AppArmor-Profil (Agenten)">{sb.data?.docker.lab_apparmor === "autonomous-lab-agent" ? <Badge tone="ok">eigenes Profil</Badge> : <Badge tone="warn">{sb.data?.docker.lab_apparmor ?? "…"}</Badge>}</Row>
            {fw.error && <ErrorLine error={fw.error} />}
          </div>}
        </Panel>
        <Panel title="Isolationstest (Preflight)" right={<div className="flex gap-2">
          <Button small onClick={() => run("C")} disabled={!!busy}>{busy === "C" ? "läuft …" : "Zone C prüfen"}</Button>
          <Button small onClick={() => run("A")} disabled={!!busy}>{busy === "A" ? "läuft …" : "Zone A prüfen"}</Button></div>}>
          <p className="text-mute mb-2">Ein Probe-Container versucht aktiv, Host, Router, Internet und Docker zu erreichen. Jeder Treffer sperrt den Simulationsstart.</p>
          <ErrorLine error={err} />
          {pf && <PreflightView pf={pf} />}
        </Panel>
      </div>
      <Panel title="Netzwerkzonen">
        <Table head={["Netz", "Zone", "Bridge", "Subnetz", "Typ"]} empty="keine Lab-Netze">
          <tr><td><Mono>—</Mono></td><td><Badge>B · Build</Badge></td><td className="text-mute">—</td><td className="text-mute">—</td><td className="text-mute">kein Netz (--network none)</td></tr>
          {(sb.data?.networks ?? []).map(n => (
            <tr key={n.name}><td><Mono>{n.name}</Mono></td><td><Badge tone={n.zone === "repo" ? "white" : "mute"}>{n.zone === "repo" ? "A · Repository" : n.zone?.startsWith("sim") ? "C · Simulation" : n.zone}</Badge></td>
              <td><Mono>{n.bridge}</Mono></td><td><Mono className="text-mute">{n.subnet}</Mono></td>
              <td>{n.internal ? <Badge tone="ok">intern</Badge> : <Badge tone="warn">Ausgang (nur Proxy)</Badge>}</td></tr>))}
        </Table>
      </Panel>
      <Panel title="Aktive Lab-Container">
        <ErrorLine error={sb.data?.docker.error ?? null} />
        <Table head={["Name", "Status", "Zone", "Agent / Team", "Netze", "Limits", "Sicherheitsprofil"]} empty="keine Lab-Container">
          {(sb.data?.containers ?? []).map(c => (
            <tr key={c.name}>
              <td><Mono>{c.name}</Mono></td><td><Badge tone={c.status === "running" ? "ok" : "mute"}>{c.status}</Badge></td>
              <td>{c.zone}</td><td>{c.team ? <Badge tone={teamTone(c.team)}>{c.team}</Badge> : <span className="text-mute">—</span>}</td>
              <td><Mono className="text-mute">{c.networks.join(", ")}</Mono></td>
              <td className="text-mute whitespace-nowrap">{(c.limits.nano_cpus / 1e9).toFixed(1)} CPU · {Math.round(c.limits.memory / 1048576)} MB · {c.limits.pids} PIDs</td>
              <td className="text-mute"><Mono>user {c.security.user}</Mono> · {c.security.read_only ? "read-only" : <span className="text-red">beschreibbar</span>} · caps: {c.security.cap_add.join(",") || "keine"}</td>
            </tr>))}
        </Table>
      </Panel>
      <Panel title="Blockierte Verbindungen (nftables-Zähler)" right={<span className="text-mute">Pakete seit Laden der Regeln</span>}>
        <Table head={["Regel", "verworfene Pakete"]} empty="keine Zähler (Firewall nicht aktiv?)">
          {Object.entries(fw?.drop_counters ?? {}).map(([k, v]) => (
            <tr key={k}><td><Mono>{k.replace(/^al: /, "")}</Mono></td>
              <td className={`tabular-nums ${v > 0 ? "text-warn" : "text-mute"}`}>{v}</td></tr>))}
        </Table>
        <p className="text-mute mt-2">Zähler steigen auch durch die eigenen Isolationstests (Preflight), da diese absichtlich verbotene Ziele ansprechen.</p>
      </Panel>
    </div>
  );
}

function PreflightView({ pf }: { pf: Preflight }) {
  const results = [
    ...Object.entries(pf.report.probes).flatMap(([p, v]) => (v.results ?? []).map(r => ({ ...r, probe: p }))),
    ...pf.report.extra.map(r => ({ ...r, probe: "extra" })),
  ];
  const failed = results.filter(r => !r.pass);
  const [all, setAll] = useState(false);
  return (
    <div>
      <div className="flex items-center gap-2 mb-2">
        {okBadge(pf.ok, "BESTANDEN", "FEHLGESCHLAGEN")}
        <span className="text-mute">Zone {pf.zone} · {results.length} Prüfungen · {failed.length} Fehler · {pf.duration_s}s</span>
        <span className="ml-auto"><Button small onClick={() => setAll(v => !v)}>{all ? "nur Fehler" : "alle zeigen"}</Button></span>
      </div>
      {!pf.report.firewall.ok && <ErrorLine error={`Firewall: ${pf.report.firewall.error ?? "nicht ok"}`} />}
      <div className="max-h-72 overflow-y-auto">
        <Table head={["", "Prüfung", "erwartet", "Ergebnis"]}>
          {(all ? results : failed).map((r, i) => (
            <tr key={i}><td>{r.pass ? <span className="text-ok">✔</span> : <span className="text-red">✘</span>}</td>
              <td><Mono>{r.check}</Mono></td><td className="text-mute">{r.expect ?? ""}</td>
              <td className="text-mute"><Mono>{r.got ?? String(r.detail ?? "")}</Mono></td></tr>))}
        </Table>
      </div>
    </div>
  );
}

// ======================= EVENTS / AUDIT =======================
function EventsTable({ events, compact }: { events: LabEvent[]; compact?: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Table head={compact ? ["#", "Zeit", "Typ", "Aktion", "Status", "Dauer"] : ["#", "Zeit", "Typ", "Team", "Agent", "Aktion", "Status", "Dauer", "Hash"]} empty="keine Ereignisse">
      {events.flatMap(e => [
        <tr key={e.id} className="cursor-pointer" onClick={() => setOpen(open === e.id ? null : e.id)}>
          <td><Mono className="text-mute">{e.seq}</Mono></td>
          <td className="whitespace-nowrap text-mute">{fmtTime(e.ts)}</td>
          <td><Badge tone={e.type === "SECURITY_EVENT" ? "warn" : e.type === "POLICY_DECISION" ? "white" : "mute"}>{e.type}</Badge></td>
          {!compact && <td>{e.team ? <Badge tone={teamTone(e.team)}>{e.team}</Badge> : ""}</td>}
          {!compact && <td><Mono className="text-mute">{e.agent_id?.slice(0, 8) ?? ""}</Mono></td>}
          <td><Mono>{e.action}</Mono></td>
          <td><Badge tone={["FAIL", "DENIED", "BLOCKED", "ERROR"].includes(e.status) ? "bad" : e.status === "OK" || e.status === "PASS" || e.status === "ALLOWED" ? "ok" : "warn"}>{e.status}</Badge></td>
          <td className="tabular-nums text-mute">{e.duration_ms != null ? `${Math.round(e.duration_ms)} ms` : ""}</td>
          {!compact && <td><Mono className="text-mute">{e.hash.slice(0, 12)}…</Mono></td>}
        </tr>,
        open === e.id && (
          <tr key={e.id + "-d"}><td colSpan={9}>
            <pre className="bg-bg border border-line rounded p-2 text-[11px] whitespace-pre-wrap max-h-72 overflow-y-auto">
              {JSON.stringify({ id: e.id, simulation_id: e.simulation_id, agent_id: e.agent_id, tool_id: e.tool_id, parameters: e.parameters, resources: e.resources, payload: e.payload, prev_hash: e.prev_hash, hash: e.hash }, null, 2)}
            </pre></td></tr>),
      ])}
    </Table>
  );
}

export function EventTimeline() {
  const [type, setType] = useState("");
  const ev = usePoll(() => api.events({ type, limit: 1000 }), 5000, [type]);
  const list = [...(ev.data ?? [])].reverse();
  return (
    <Panel title="Ereignis-Zeitleiste" right={
      <select className="bg-panel2 border border-line rounded px-2 py-0.5" value={type} onChange={e => setType(e.target.value)}>
        <option value="">alle Typen</option>{EVENT_TYPES.map(t => <option key={t}>{t}</option>)}
      </select>}>
      <ErrorLine error={ev.error} />
      <p className="text-mute mb-2">Neueste zuerst · max. 1000 · Klick zeigt Details</p>
      <EventsTable events={list} />
    </Panel>
  );
}

export function AuditLogs() {
  const v = usePoll(api.verify, 0);
  const all = usePoll(() => api.events({ limit: 1000 }), 0);
  const counts: Record<string, number> = {};
  (all.data ?? []).forEach(e => { counts[e.type] = (counts[e.type] ?? 0) + 1; });
  const d = v.data;
  return (
    <div className="grid gap-3">
      <Panel title="Integrität des Protokolls" right={<Button small onClick={() => { v.reload(); all.reload(); }}>Jetzt prüfen</Button>}>
        <ErrorLine error={v.error} />
        {d && <div className="grid md:grid-cols-4 gap-2">
          <Stat label="Hashkette" value={d.ok ? "INTAKT" : "BESCHÄDIGT"} tone={d.ok ? "ok" : "bad"} sub={d.reason ?? `${d.checked} Ereignisse geprüft`} />
          <Stat label="Anker (Datei)" value={d.anchors.ok ? "PASSEN" : "WIDERSPRUCH"} tone={d.anchors.ok ? "ok" : "bad"} sub={`${d.anchors.checked} Anker`} />
          <Stat label="Erstes fehlerhaftes" value={d.first_bad_seq ?? "—"} />
          <Stat label="Kettenkopf" value={<Mono>{d.head_hash.slice(0, 16)}…</Mono>} />
        </div>}
        {d?.anchors.problems.map(p => <ErrorLine key={p} error={p} />)}
        <p className="text-mute mt-3">Schutz: Datenbank-Trigger verbieten Ändern/Löschen · jedes Ereignis enthält den Hash des vorherigen · Kettenkopf wird beim Start, Stopp und Not-Aus in eine Datei außerhalb der Datenbank geschrieben.</p>
      </Panel>
      <Panel title="Ereignisse nach Typ">
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
          {EVENT_TYPES.map(t => <Stat key={t} label={t} value={counts[t] ?? 0} />)}
        </div>
      </Panel>
    </div>
  );
}

// ======================= SETTINGS =======================
export function SystemSettings({ features, health }: { features: Features | null; health: Health | null }) {
  return (
    <div className="grid gap-3">
      <Panel title="System">
        <div className="space-y-1.5 max-w-xl">
          <Row k="Version Control Plane"><Mono>{health?.version}</Mono></Row>
          <Row k="API">http://127.0.0.1:8900 (nur lokal)</Row>
          <Row k="GPU-Parallelität">{health?.scheduler.concurrency} Modellaufruf gleichzeitig</Row>
          <Row k="Konfiguration">Umgebungsvariablen AL_* bzw. ~/autonomous-lab/.env</Row>
          <Row k="Backup">scripts/backup.sh create | list | verify | restore</Row>
        </div>
        <p className="text-mute mt-3">Sicherheitsrelevante Einstellungen (Firewall, Zonen, Härtungsprofil) sind absichtlich nicht über die Oberfläche änderbar.</p>
      </Panel>
      <Panel title="Funktionsstatus">
        <Table head={["Modul", "Status", "Phase", "Hinweis"]}>
          {Object.entries(features ?? {}).map(([k, f]) => (
            <tr key={k}><td><Mono>{k}</Mono></td>
              <td><Badge tone={f.status === "available" ? "ok" : f.status === "partial" ? "warn" : "mute"}>{f.status === "available" ? "verfügbar" : f.status === "partial" ? "teilweise" : "nicht verfügbar"}</Badge></td>
              <td className="text-mute">{f.phase}</td><td className="text-mute">{f.note ?? ""}</td></tr>))}
        </Table>
      </Panel>
    </div>
  );
}

// ======================= KALI TOOL REGISTRY (Phase 4) =======================
const CAT_LABEL: Record<string, string> = { recon: "Aufklärung", analysis: "Analyse", defense: "Verteidigung" };

export function KaliToolRegistry() {
  const tools = usePoll(api.tools, 0);
  const list = tools.data ?? [];
  return (
    <div className="grid gap-3">
      <Panel title="Werkzeug-Katalog" right={<span className="text-mute">{list.filter(t => t.available).length} automatisierbar</span>}>
        <p className="text-mute mb-3">Werkzeuge sind <b>registrierte Operationen</b> mit festem Parameterschema. Ein Agent
          wählt nur Werkzeug + Parameter; die Control Plane baut das Kommando und führt es ausschließlich in
          Zone C gegen Simulationsziele aus. Freie Kommandos sind nicht möglich.</p>
        <Table head={["Werkzeug", "Name", "Kategorie", "Teams", "Programm", "Parameter", "Zeitlimit", "Status"]} empty="keine Werkzeuge">
          {list.map(t => (
            <tr key={t.id}>
              <td><Mono>{t.id}</Mono></td>
              <td>{t.name}</td>
              <td>{CAT_LABEL[t.category] ?? t.category}</td>
              <td>{t.teams.map(tm => <Badge key={tm} tone={teamTone(tm)}>{tm}</Badge>)}</td>
              <td><Mono className="text-mute">{t.binary}</Mono></td>
              <td className="text-mute">{t.params.map(p => p.name + (p.required ? "" : "?")).join(", ") || "—"}</td>
              <td className="tabular-nums text-mute">{t.timeout_s ? `${t.timeout_s}s` : "—"}</td>
              <td>{t.available ? <Badge tone="ok">automatisierbar</Badge> : <Badge tone="warn">nur manuell</Badge>}</td>
            </tr>))}
        </Table>
      </Panel>
      <PolicyPreview tools={list} />
    </div>
  );
}

function PolicyPreview({ tools }: { tools: ToolSpec[] }) {
  const agents = usePoll(() => api.agents(), 0);
  const [agentId, setAgentId] = useState("");
  const [toolId, setToolId] = useState("");
  const [target, setTarget] = useState("web01");
  const [ports, setPorts] = useState("1-1024");
  const [res, setRes] = useState<ToolPreview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const inp = "bg-panel2 border border-line rounded px-2 py-1 w-full";
  const spec = tools.find(t => t.id === toolId);
  const run = async () => {
    setErr(null); setRes(null);
    const params: Record<string, unknown> = {};
    if (spec?.needs_target) params.target = target;
    if (spec?.params.some(p => p.name === "ports")) params.ports = ports;
    try {
      setRes(await api.toolPreview({ agent_id: agentId, tool_id: toolId, params, targets: target ? [target] : [] }));
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <Panel title="Policy-Trockenlauf" right={<span className="text-mute">prüft die White-Team-Entscheidung, führt nichts aus</span>}>
      <div className="grid gap-2 md:grid-cols-4">
        <label>Agent<select className={inp} value={agentId} onChange={e => setAgentId(e.target.value)}>
          <option value="">– wählen –</option>
          {(agents.data ?? []).map(a => <option key={a.id} value={a.id}>{a.name} ({a.team})</option>)}</select></label>
        <label>Werkzeug<select className={inp} value={toolId} onChange={e => setToolId(e.target.value)}>
          <option value="">– wählen –</option>
          {tools.filter(t => t.available).map(t => <option key={t.id} value={t.id}>{t.id}</option>)}</select></label>
        <label>Ziel (Sim-Name)<input className={inp} value={target} onChange={e => setTarget(e.target.value)} /></label>
        <label>Ports<input className={inp} value={ports} onChange={e => setPorts(e.target.value)}
          disabled={!spec?.params.some(p => p.name === "ports")} /></label>
      </div>
      <div className="mt-2"><Button tone="primary" onClick={run} disabled={!agentId || !toolId}>Prüfen</Button></div>
      <ErrorLine error={err} />
      {res && (
        <div className="mt-3 p-3 bg-bg border border-line rounded">
          <div className="flex items-center gap-2 mb-1">
            {res.allowed ? <Badge tone="ok">ERLAUBT</Badge> : <Badge tone="bad">ABGELEHNT</Badge>}
            <span className="text-mute">{res.reason}</span>
          </div>
          {res.allowed && <div className="text-[12px]">Kommando in der Sandbox: <Mono className="text-text">{res.argv.join(" ")}</Mono></div>}
        </div>
      )}
    </Panel>
  );
}

// ======================= REPOSITORY MANAGER (Phase 4) =======================
const REPO_TONE: Record<string, Parameters<typeof Badge>[0]["tone"]> = {
  DISCOVERED: "mute", FETCHED: "blue", SCANNED: "warn", APPROVED: "ok", REJECTED: "bad", INSTALLED: "ok",
};

export function RepositoryManager() {
  const repos = usePoll(api.repos, 4000);
  const [url, setUrl] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inp = "bg-panel2 border border-line rounded px-2 py-1 w-full";
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr(null);
    try { await fn(); } catch (e) { setErr((e as Error).message); }
    setBusy(false); repos.reload();
  };
  const add = () => act(async () => { await api.repoDiscover(url.trim()); setUrl(""); });
  return (
    <div className="grid gap-3">
      <Panel title="Repository hinzufügen" right={<span className="text-mute">nur GitHub-Allowlist</span>}>
        <p className="text-mute mb-2">Quellen müssen auf der Allowlist liegen (github.com u. a.). Die Pipeline ist auditiert:
          jeder Schritt erzeugt ein Ereignis. <b>Es wird kein Fremdcode ausgeführt</b> – „Installieren" vermerkt nur die Freigabe.</p>
        <div className="flex gap-2">
          <input className={inp} placeholder="https://github.com/owner/repo" value={url}
            onChange={e => setUrl(e.target.value)} onKeyDown={e => e.key === "Enter" && url && add()} />
          <Button tone="primary" onClick={add} disabled={!url || busy}>Erfassen</Button>
        </div>
        <ErrorLine error={err} />
      </Panel>
      <Panel title="Repositories" right={<span className="text-mute">{(repos.data ?? []).length} erfasst</span>}>
        <ErrorLine error={repos.error} />
        <Table head={["Name", "URL", "Status", "Prüfung", "Grund", "Aktionen"]} empty="keine Repositories erfasst">
          {(repos.data ?? []).map(r => (
            <tr key={r.id}>
              <td><Mono>{r.name}</Mono></td>
              <td className="text-mute max-w-[22ch] truncate" title={r.url}>{r.url}</td>
              <td><Badge tone={REPO_TONE[r.state]}>{r.state}</Badge></td>
              <td className="text-mute">{typeof r.scan.verdict === "string" ? String(r.scan.verdict) : "—"}</td>
              <td className="text-mute max-w-[20ch] truncate" title={r.reason}>{r.reason || "—"}</td>
              <td><RepoActions repo={r} busy={busy} act={act} /></td>
            </tr>))}
        </Table>
      </Panel>
    </div>
  );
}

function RepoActions({ repo, busy, act }: { repo: Repo; busy: boolean; act: (fn: () => Promise<unknown>) => void }) {
  const r = repo;
  const btns: React.ReactNode[] = [];
  if (r.state === "DISCOVERED") btns.push(<Button key="f" small disabled={busy} onClick={() => act(() => api.repoAction(r.id, "fetch"))}>Abrufen</Button>);
  if (r.state === "FETCHED") btns.push(
    <Button key="sc" small disabled={busy} onClick={() => act(() => api.repoScan(r.id, "clean"))}>Prüfung: sauber</Button>,
    <Button key="sf" small disabled={busy} onClick={() => act(() => api.repoScan(r.id, "findings"))}>Prüfung: Funde</Button>);
  if (r.state === "SCANNED") btns.push(<Button key="a" small tone="primary" disabled={busy} onClick={() => act(() => api.repoAction(r.id, "approve"))}>Freigeben</Button>);
  if (r.state === "APPROVED") btns.push(<Button key="i" small tone="primary" disabled={busy} onClick={() => act(() => api.repoAction(r.id, "install"))}>Installieren</Button>);
  if (!["REJECTED", "INSTALLED"].includes(r.state)) btns.push(<Button key="x" small tone="danger" disabled={busy} onClick={() => act(() => api.repoAction(r.id, "reject", "manuell abgelehnt"))}>Ablehnen</Button>);
  return <div className="flex flex-wrap gap-1">{btns.length ? btns : <span className="text-mute">—</span>}</div>;
}

// ======================= SCENARIO BUILDER (Phase 5) =======================
export function ScenarioBuilder() {
  const scen = usePoll(api.scenarios, 0);
  return (
    <div className="grid gap-3">
      <Panel title="Szenario-Vorlagen" right={<span className="text-mute">{(scen.data ?? []).length} Szenarien</span>}>
        <p className="text-mute mb-3">Ein Szenario beschreibt die Laborumgebung: welche Ziele laufen und welche Lernziele
          erreicht werden sollen. Lernziele werden ausschließlich aus echten Fakten (Werkzeugergebnissen) bewertet.
          <br />Eigene Szenarien kannst du unter <b>Live Simulation → „+ Neue Simulation" → „Eigenes Szenario"</b> als
          JSON anlegen und vorab prüfen lassen.</p>
        <ErrorLine error={scen.error} />
        <div className="grid gap-3 md:grid-cols-2">
          {(scen.data ?? []).map(s => <ScenarioCard key={s.id} s={s} />)}
        </div>
      </Panel>
    </div>
  );
}

function ScenarioCard({ s }: { s: Scenario }) {
  return (
    <div className="bg-panel2 border border-line rounded p-3">
      <div className="flex items-center justify-between mb-1">
        <span className="font-semibold">{s.name}</span><Mono className="text-mute">{s.id}</Mono>
      </div>
      <p className="text-mute mb-2">{s.description}</p>
      <div className="text-[10px] uppercase tracking-widest text-mute mb-1">Ziele</div>
      <div className="flex flex-wrap gap-1.5 mb-2">
        {s.targets.map(t => (
          <span key={t.name} title={t.note} className="px-2 py-0.5 rounded border border-line bg-bg text-[11px]">
            <Mono>{t.name}</Mono> {t.kind === "abstract" ? <Badge tone="warn">ABSTRACT</Badge> : <span className="text-mute">Dienst</span>}
          </span>))}
      </div>
      <div className="text-[10px] uppercase tracking-widest text-mute mb-1">Lernziele</div>
      <div className="space-y-0.5">
        {s.objectives.map(o => (
          <div key={o.id} className="flex items-center gap-2 text-[12px]">
            <Badge tone={teamTone(o.team)}>{o.team}</Badge>
            <span className="flex-1">{o.description}</span><span className="text-mute tabular-nums">{o.points} P</span>
          </div>))}
      </div>
    </div>
  );
}

// ======================= LIVE SIMULATION (Phase 5) =======================
export function LiveSimulation() {
  const sims = usePoll(api.simulations, 4000);
  const scen = usePoll(api.scenarios, 0);
  const agents = usePoll(() => api.agents(), 10000);
  const [sel, setSel] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const current = (sims.data ?? []).find(s => s.id === sel) ?? null;
  return (
    <div className="grid gap-3">
      <Panel title="Simulationen" right={<Button small onClick={() => setShowNew(v => !v)}>{showNew ? "Abbrechen" : "+ Neue Simulation"}</Button>}>
        {showNew && <NewSimulation scenarios={scen.data ?? []} agents={agents.data ?? []}
          onDone={() => { setShowNew(false); sims.reload(); }} />}
        <ErrorLine error={sims.error} />
        <Table head={["Name", "Szenario", "Status", "Punkte R/B", "Lernziele", "Start"]} empty="keine Simulationen">
          {(sims.data ?? []).map(s => (
            <tr key={s.id} onClick={() => setSel(s.id)} className={`cursor-pointer ${sel === s.id ? "bg-panel2" : ""}`}>
              <td><Mono>{s.name}</Mono></td>
              <td className="text-mute">{s.scenario}</td>
              <td><SimStateBadge state={s.state} /></td>
              <td className="tabular-nums">{s.result?.red_score ?? "–"} / {s.result?.blue_score ?? "–"}</td>
              <td className="tabular-nums text-mute">{s.result?.met != null ? `${s.result.met}/${s.result.of}` : "—"}</td>
              <td className="text-mute">{s.started_at ? fmtTime(s.started_at) : "—"}</td>
            </tr>))}
        </Table>
      </Panel>
      {current && <SimulationDetail sim={current} agents={agents.data ?? []} onChange={sims.reload} onClose={() => setSel(null)} />}
      <SimGallery sims={sims.data ?? []} onSelect={setSel} selected={sel} />
    </div>
  );
}

function SimGallery({ sims, onSelect, selected }:
  { sims: Simulation[]; onSelect: (id: string) => void; selected: string | null }) {
  const withResult = sims.filter(s => s.result && (s.result.objectives ?? []).length > 0);
  const running = sims.filter(s => s.state === "RUNNING").length;
  return (
    <Panel title="Live-Übersicht" right={<span className="text-mute">{running} laufend · {sims.length} gesamt</span>}>
      {withResult.length === 0 ? (
        <div className="text-mute text-[13px]">Noch keine bewerteten Durchläufe. Lege oben eine Simulation an,
          starte sie und drücke „Autonom ausführen" – hier erscheinen dann die Punktestände grafisch.</div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {withResult.map(s => {
            const r = s.result; const objs = r.objectives ?? [];
            const rp = r.total_red ? (100 * (r.red_score ?? 0)) / r.total_red : 0;
            const bp = r.total_blue ? (100 * (r.blue_score ?? 0)) / r.total_blue : 0;
            return (
              <button key={s.id} onClick={() => onSelect(s.id)}
                className={`text-left border rounded-md p-3 bg-panel2 hover:bg-line/40 transition-colors ${selected === s.id ? "border-blue" : "border-line"}`}>
                <div className="flex items-center justify-between mb-2">
                  <Mono className="font-semibold truncate">{s.name}</Mono>
                  <SimStateBadge state={s.state} />
                </div>
                <div className="space-y-1.5">
                  <div>
                    <div className="flex justify-between text-[11px] mb-0.5"><span className="text-red">RED</span><span className="tabular-nums text-mute">{r.red_score ?? 0}/{r.total_red ?? 0}</span></div>
                    <Bar value={rp} tone="bad" />
                  </div>
                  <div>
                    <div className="flex justify-between text-[11px] mb-0.5"><span className="text-blue">BLUE</span><span className="tabular-nums text-mute">{r.blue_score ?? 0}/{r.total_blue ?? 0}</span></div>
                    <Bar value={bp} tone="ok" />
                  </div>
                </div>
                <div className="flex flex-wrap gap-1 mt-2">
                  {objs.map(o => <span key={o.id} title={o.description} className={`h-2 w-5 rounded-sm ${o.met ? (o.team === "RED" ? "bg-red" : "bg-ok") : "bg-line"}`} />)}
                </div>
                <div className="text-[11px] text-mute mt-1.5">{s.scenario} · {objs.filter(o => o.met).length}/{objs.length} Lernziele</div>
              </button>);
          })}
        </div>
      )}
    </Panel>
  );
}

const SIM_TONE: Record<string, Parameters<typeof Badge>[0]["tone"]> = {
  CREATED: "mute", PREFLIGHT: "warn", RUNNING: "ok", COMPLETED: "blue", STOPPED: "mute", FAILED: "bad",
};
function SimStateBadge({ state }: { state: string }) { return <Badge tone={SIM_TONE[state] ?? "mute"}>{state}</Badge>; }

const CUSTOM_TEMPLATE = JSON.stringify({
  id: "mein-szenario", name: "Mein Szenario", description: "Kurzbeschreibung",
  targets: [{ name: "web01", kind: "service", command: ["python3", "-m", "http.server", "8080", "-d", "/work"] }],
  objectives: [
    { id: "r-port", team: "RED", kind: "red_open_port", description: "Red findet Port 8080 auf web01", points: 10, params: { target: "web01", port: 8080 } },
    { id: "b-inv", team: "BLUE", kind: "blue_port_inventory", description: "Blue erfasst die Ports von web01", points: 10, params: { target: "web01" } },
  ],
}, null, 2);

function NewSimulation({ scenarios, agents, onDone }:
  { scenarios: Scenario[]; agents: Agent[]; onDone: () => void }) {
  const [mode, setMode] = useState<"template" | "custom">("template");
  const [scenarioId, setScenarioId] = useState("");
  const [customText, setCustomText] = useState(CUSTOM_TEMPLATE);
  const [check, setCheck] = useState<{ ok: boolean; msg: string } | null>(null);
  const [name, setName] = useState("");
  const [sel, setSel] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const inp = "bg-panel2 border border-line rounded px-2 py-1 w-full";
  const toggle = (id: string) => setSel(s => s.includes(id) ? s.filter(x => x !== id) : [...s, id]);
  const parseCustom = (): unknown => JSON.parse(customText);
  const validate = async () => {
    setCheck(null);
    try {
      const r = await api.scenarioValidate(parseCustom());
      setCheck({ ok: r.ok, msg: r.ok ? "Szenario ist gültig." : (r.error ?? "ungültig") });
    } catch (e) { setCheck({ ok: false, msg: `JSON-Fehler: ${(e as Error).message}` }); }
  };
  const save = async () => {
    setErr(null);
    try {
      const body = mode === "template"
        ? { scenario_id: scenarioId, agent_ids: sel, name }
        : { custom: parseCustom(), agent_ids: sel, name };
      await api.simulationCreate(body); onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="mb-3 p-3 bg-bg border border-line rounded grid gap-2">
      <div className="flex gap-2 text-[12px]">
        <button onClick={() => setMode("template")} className={`px-2 py-0.5 rounded border ${mode === "template" ? "border-blue bg-blue/10" : "border-line"}`}>Vorlage</button>
        <button onClick={() => setMode("custom")} className={`px-2 py-0.5 rounded border ${mode === "custom" ? "border-blue bg-blue/10" : "border-line"}`}>Eigenes Szenario</button>
      </div>
      {mode === "template" ? (
        <div className="grid md:grid-cols-2 gap-2">
          <label>Szenario<select className={inp} value={scenarioId} onChange={e => setScenarioId(e.target.value)}>
            <option value="">– wählen –</option>
            {scenarios.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
          <label>Name (optional)<input className={inp} value={name} onChange={e => setName(e.target.value)} placeholder="z. B. Lauf 1" /></label>
        </div>
      ) : (
        <div className="grid gap-2">
          <label>Szenario (JSON)<textarea className={`${inp} font-mono text-[11px]`} rows={12} value={customText}
            onChange={e => { setCustomText(e.target.value); setCheck(null); }} /></label>
          <label>Name (optional)<input className={inp} value={name} onChange={e => setName(e.target.value)} /></label>
          <div className="flex items-center gap-2">
            <Button small onClick={validate}>Prüfen</Button>
            {check && <span className={check.ok ? "text-ok text-[12px]" : "text-red text-[12px]"}>{check.ok ? "✔ " : "✘ "}{check.msg}</span>}
          </div>
        </div>
      )}
      <div>
        <div className="text-mute text-[10px] uppercase tracking-widest mb-1">Agenten</div>
        {agents.length === 0 ? <span className="text-mute">keine Agenten – bitte zuerst anlegen</span> :
          <div className="flex flex-wrap gap-2">
            {agents.map(a => (
              <label key={a.id} className={`flex items-center gap-1.5 px-2 py-1 rounded border cursor-pointer text-[11px] ${sel.includes(a.id) ? "border-blue bg-blue/10" : "border-line bg-panel2"}`}>
                <input type="checkbox" checked={sel.includes(a.id)} onChange={() => toggle(a.id)} />
                <Mono>{a.name}</Mono> <Badge tone={teamTone(a.team)}>{a.team}</Badge>
              </label>))}
          </div>}
      </div>
      <div className="flex items-center gap-2">
        <Button tone="primary" onClick={save} disabled={sel.length === 0 || (mode === "template" && !scenarioId)}>Anlegen</Button>
        <span className="text-mute">Starten erst nach dem Anlegen (mit Sicherheits-Preflight).</span>
      </div>
      <ErrorLine error={err} />
    </div>
  );
}

function SimulationDetail({ sim, agents, onChange, onClose }:
  { sim: Simulation; agents: Agent[]; onChange: () => void; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const auto = usePoll(() => api.autorunStatus(sim.id), sim.state === "RUNNING" ? 1500 : 0, [sim.id]);
  const autorunning = auto.data?.running ?? false;
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr(null);
    try { await fn(); } catch (e) { setErr((e as Error).message); }
    setBusy(false); onChange();
  };
  const startAuto = async () => {
    setErr(null);
    try { await api.autorun(sim.id, { max_rounds: 6, max_steps: 30 }); auto.reload(); }
    catch (e) { setErr((e as Error).message); }
  };
  const simAgents = agents.filter(a => (sim.spec.agent_ids ?? []).includes(a.id));
  const targets = Object.keys(sim.spec.targets ?? {});
  const res = sim.result ?? {};
  return (
    <Panel title={<>Simulation · <span className="text-text normal-case tracking-normal">{sim.name}</span></>}
      right={<div className="flex gap-2">
        {sim.state === "CREATED" && <Button small tone="primary" disabled={busy} onClick={() => act(() => api.simulationStart(sim.id))}>Starten</Button>}
        {sim.state === "RUNNING" && !autorunning && <Button small tone="primary" disabled={busy} onClick={startAuto}>▶ Autonom ausführen</Button>}
        {sim.state === "RUNNING" && autorunning && <Badge tone="warn">autonom läuft …</Badge>}
        {sim.state === "RUNNING" && <Button small disabled={busy} onClick={() => act(() => api.simulationEvaluate(sim.id))}>Bewerten</Button>}
        {["RUNNING", "CREATED", "PREFLIGHT"].includes(sim.state) && <Button small tone="danger" disabled={busy} onClick={() => act(() => api.simulationStop(sim.id))}>Stoppen</Button>}
        <Button small onClick={onClose}>✕</Button></div>}>
      <ErrorLine error={err} />
      <div className="grid md:grid-cols-4 gap-3 mb-3">
        <Stat label="Status" value={<SimStateBadge state={sim.state} />} />
        <Stat label="Punkte Red" value={res.red_score != null ? `${res.red_score}` : "–"} sub={res.total_red != null ? `von ${res.total_red}` : ""} tone="bad" />
        <Stat label="Punkte Blue" value={res.blue_score != null ? `${res.blue_score}` : "–"} sub={res.total_blue != null ? `von ${res.total_blue}` : ""} tone="ok" />
        <Stat label="Lernziele erfüllt" value={res.met != null ? `${res.met} / ${res.of}` : "—"} />
      </div>
      {res.error && <ErrorLine error={`${res.error}${res.failures ? "\n• " + res.failures.join("\n• ") : ""}`} />}
      <SimScoreboard sim={sim} />
      {(res.objectives ?? []).length > 0 && (
        <Table head={["", "Team", "Lernziel", "Punkte", "Status"]} empty="">
          {res.objectives!.map(o => (
            <tr key={o.id}>
              <td>{o.met ? "✔" : "·"}</td>
              <td><Badge tone={teamTone(o.team)}>{o.team}</Badge></td>
              <td>{o.description}</td>
              <td className="tabular-nums text-mute">{o.points}</td>
              <td>{o.met ? <Badge tone="ok">erfüllt</Badge> : <Badge tone="mute">offen</Badge>}</td>
            </tr>))}
        </Table>)}
      {sim.state === "RUNNING" && <SimLiveLog simId={sim.id} active={autorunning} />}
      {sim.state === "RUNNING" && <RunTool sim={sim} agents={simAgents} targets={targets} onRan={onChange} />}
    </Panel>
  );
}

function SimLiveLog({ simId, active }: { simId: string; active: boolean }) {
  const ev = usePoll(() => api.events({ simulation_id: simId, limit: 200 }), active ? 1500 : 6000, [simId]);
  const steps = (ev.data ?? []).filter(e =>
    ["AGENT_CLAIM", "POLICY_DECISION", "TOOL_RESULT", "SIMULATION_EVENT"].includes(e.type));
  const last = steps.slice(-14);
  const label = (e: LabEvent): string => {
    const p = e.payload as Record<string, unknown>;
    if (e.type === "AGENT_CLAIM") return `schlägt vor: ${String(p.tool ?? "—")}`;
    if (e.action === "tool.policy") return `Policy: ${e.status === "ALLOWED" ? "erlaubt" : "abgelehnt"} ${e.tool_id ?? ""}`;
    if (e.type === "TOOL_RESULT") { const f = p.facts as Record<string, unknown> | undefined;
      return `Ergebnis ${e.tool_id ?? ""}: ${f ? String(f.kind) : e.status}`; }
    return e.action;
  };
  return (
    <div className="mt-3 p-3 bg-bg border border-line rounded">
      <div className="flex items-center gap-2 text-[10px] uppercase tracking-widest text-mute mb-2">
        <span>Live-Verlauf</span>
        {active ? <Badge tone="warn">autonom läuft …</Badge> : <span className="text-mute">zuletzt</span>}
      </div>
      {last.length === 0 ? <div className="text-mute text-[12px]">noch keine Schritte</div> :
        <div className="space-y-0.5 max-h-56 overflow-y-auto">
          {[...last].reverse().map(e => (
            <div key={e.id} className="flex items-center gap-2 text-[12px]">
              <Mono className="text-mute w-10 text-right">#{e.seq}</Mono>
              {e.team && <Badge tone={teamTone(e.team)}>{e.team}</Badge>}
              <span className={e.status === "DENIED" ? "text-warn" : ""}>{label(e)}</span>
              <span className="text-mute ml-auto whitespace-nowrap">{fmtTime(e.ts).split(", ")[1] ?? ""}</span>
            </div>))}
        </div>}
    </div>
  );
}

function RunTool({ sim, agents, targets, onRan }:
  { sim: Simulation; agents: Agent[]; targets: string[]; onRan: () => void }) {
  const tools = usePoll(api.tools, 0);
  const [agentId, setAgentId] = useState(agents[0]?.id ?? "");
  const [toolId, setToolId] = useState("");
  const [target, setTarget] = useState(targets[0] ?? "");
  const [ports, setPorts] = useState("8070-8090");
  const [out, setOut] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inp = "bg-panel2 border border-line rounded px-2 py-1 w-full";
  const agent = agents.find(a => a.id === agentId);
  const avail = (tools.data ?? []).filter(t => t.available && agent && t.teams.includes(agent.team)
    && (agent.tool_permissions ?? []).includes(t.id));
  const spec = (tools.data ?? []).find(t => t.id === toolId);
  const run = async () => {
    setBusy(true); setErr(null); setOut(null);
    const params: Record<string, unknown> = {};
    if (spec?.needs_target) params.target = target;
    if (spec?.params.some(p => p.name === "ports")) params.ports = ports;
    try {
      const r = await api.simulationTool(sim.id, { agent_id: agentId, tool_id: toolId, params });
      setOut(r.allowed ? `✔ ${r.reason} — ${JSON.stringify(r.facts)}` : `✘ abgelehnt: ${r.reason}`);
      onRan();
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  return (
    <div className="mt-3 p-3 bg-bg border border-line rounded">
      <div className="text-[10px] uppercase tracking-widest text-mute mb-2">Werkzeug ausführen (Policy-geprüft, nur gegen Sim-Ziele)</div>
      <div className="grid md:grid-cols-4 gap-2">
        <label>Agent<select className={inp} value={agentId} onChange={e => { setAgentId(e.target.value); setToolId(""); }}>
          {agents.map(a => <option key={a.id} value={a.id}>{a.name} ({a.team})</option>)}</select></label>
        <label>Werkzeug<select className={inp} value={toolId} onChange={e => setToolId(e.target.value)}>
          <option value="">– wählen –</option>
          {avail.map(t => <option key={t.id} value={t.id}>{t.id}</option>)}</select></label>
        <label>Ziel<select className={inp} value={target} onChange={e => setTarget(e.target.value)} disabled={!spec?.needs_target}>
          {targets.map(t => <option key={t}>{t}</option>)}</select></label>
        <label>Ports<input className={inp} value={ports} onChange={e => setPorts(e.target.value)}
          disabled={!spec?.params.some(p => p.name === "ports")} /></label>
      </div>
      <div className="mt-2 flex items-center gap-2">
        <Button tone="primary" disabled={!agentId || !toolId || busy} onClick={run}>Ausführen</Button>
        {avail.length === 0 && agent && <span className="text-mute">Dieser Agent hat keine passenden Werkzeugrechte.</span>}
      </div>
      <ErrorLine error={err} />
      {out && <div className="mt-2 text-[12px] whitespace-pre-wrap"><Mono>{out}</Mono></div>}
    </div>
  );
}

// ======================= PERFORMANCE ANALYTICS (Phase 6) =======================
export function PerformanceAnalytics() {
  const ov = usePoll(api.analyticsOverview, 5000);
  const sims = usePoll(api.simulations, 5000);
  const [sel, setSel] = useState<string>("");
  const done = (sims.data ?? []).filter(s => ["RUNNING", "COMPLETED", "STOPPED"].includes(s.state));
  const simId = sel || done[0]?.id || "";
  const rep = usePoll(() => simId ? api.analyticsSimulation(simId) : Promise.resolve(null), simId ? 4000 : 0, [simId]);
  const o = ov.data;
  const r = rep.data;
  const inp = "bg-panel2 border border-line rounded px-2 py-1";
  return (
    <div className="grid gap-3">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        <Stat label="Simulationen" value={o?.simulations ?? "–"} />
        <Stat label="Red gewinnt" value={o?.wins.RED ?? "–"} tone="bad" />
        <Stat label="Blue gewinnt" value={o?.wins.BLUE ?? "–"} tone="ok" />
        <Stat label="Punkte Red gesamt" value={o?.points.red ?? "–"} tone="bad" />
        <Stat label="Punkte Blue gesamt" value={o?.points.blue ?? "–"} tone="ok" />
      </div>
      <Panel title="Simulation auswerten" right={
        <select className={inp} value={simId} onChange={e => setSel(e.target.value)}>
          <option value="">– wählen –</option>
          {done.map(s => <option key={s.id} value={s.id}>{s.name} ({s.state})</option>)}
        </select>}>
        <ErrorLine error={rep.error} />
        {!r ? <div className="text-mute">keine Auswertung</div> : (
          <div className="grid gap-3">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
              <Stat label="Sieger" value={r.scores.winner} tone={r.scores.winner === "RED" ? "bad" : r.scores.winner === "BLUE" ? "ok" : undefined} />
              <Stat label="Punkte R/B" value={`${r.scores.red} / ${r.scores.blue}`} sub={`von ${r.scores.total_red} / ${r.scores.total_blue}`} />
              <Stat label="Lernziele" value={`${r.objectives_met} / ${r.objectives_total}`} />
              <Stat label="Ereignisse" value={r.events_total} sub={r.autorun ? `${r.autorun.steps} Schritte, ${r.autorun.reason}` : "manuell"} />
            </div>
            <Table head={["Agent", "Team", "Vorschläge", "erlaubt", "abgelehnt", "Werkzeug-Läufe", "offene Ports", "Modellaufrufe", "Ø Modell"]} empty="keine Agenten">
              {r.agents.map(a => (
                <tr key={a.agent_id}>
                  <td><Mono>{a.name}</Mono></td>
                  <td><Badge tone={teamTone(a.team)}>{a.team}</Badge></td>
                  <td className="tabular-nums">{a.claims}</td>
                  <td className="tabular-nums text-ok">{a.allowed}</td>
                  <td className="tabular-nums text-red">{a.denied}</td>
                  <td className="tabular-nums">{a.tool_calls}</td>
                  <td className="tabular-nums">{a.open_ports_found}</td>
                  <td className="tabular-nums">{a.model_calls}</td>
                  <td className="tabular-nums text-mute">{a.avg_model_ms ? `${a.avg_model_ms} ms` : "—"}</td>
                </tr>))}
            </Table>
            <Table head={["", "Team", "Lernziel", "Punkte", "Status"]} empty="">
              {r.objectives.map(ob => (
                <tr key={ob.id}>
                  <td>{ob.met ? "✔" : "·"}</td>
                  <td><Badge tone={teamTone(ob.team)}>{ob.team}</Badge></td>
                  <td>{ob.description}</td>
                  <td className="tabular-nums text-mute">{ob.points}</td>
                  <td>{ob.met ? <Badge tone="ok">erfüllt</Badge> : <Badge tone="mute">offen</Badge>}</td>
                </tr>))}
            </Table>
          </div>
        )}
      </Panel>
    </div>
  );
}

// ======================= MODELL-STÄRKEN (Einschätzung) =======================
const STRENGTH_TONE: Record<string, Parameters<typeof Badge>[0]["tone"]> = {
  "Code": "blue", "Reasoning": "warn", "Tool-Calling": "ok", "Vision": "blue",
  "MoE (effizient)": "mute", "Ungefiltert": "bad", "Schnell": "ok", "Stark": "warn", "Allrounder": "mute",
};
function StrengthBadge({ s }: { s: string }) {
  return <Badge tone={STRENGTH_TONE[s] ?? "mute"}>{s}</Badge>;
}

// ======================= TEAM-AUFSTELLUNG (Red/Blue) =======================
const ROLE_TOOLS: Record<string, string[]> = {
  RED_COMMANDER: ["recon.host_discovery"],
  RED_RECON: ["recon.host_discovery", "recon.port_scan", "recon.banner"],
  RED_ANALYST: ["recon.http_head", "recon.banner"],
  RED_OPERATOR: ["recon.port_scan", "recon.http_head"],
  BLUE_COMMANDER: ["defense.port_inventory"],
  BLUE_SOC_ANALYST: ["defense.port_inventory", "defense.traffic_capture"],
  BLUE_DETECTION_ENGINEER: ["defense.port_inventory", "defense.traffic_capture"],
  BLUE_INCIDENT_RESPONDER: ["defense.port_inventory"],
};

export function TeamBuilder() {
  const models = usePoll(api.models, 0);
  const existing = usePoll(() => api.agents(), 4000);
  const fits = (models.data ?? []).filter(m => m.fits_gpu_budget);
  const [model, setModel] = useState("");
  const [picks, setPicks] = useState<Record<string, boolean>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toggle = (r: string) => setPicks(p => ({ ...p, [r]: !p[r] }));
  const chosen = Object.keys(picks).filter(r => picks[r]);

  const build = async () => {
    setBusy(true); setErr(null); setMsg(null);
    let made = 0; const errs: string[] = [];
    const taken = new Set((existing.data ?? []).map(a => a.name));
    for (const role of chosen) {
      const team = role.startsWith("RED") ? "RED" : "BLUE";
      let name = `${team.toLowerCase()}-${role.split("_").slice(1).join("").toLowerCase()}`;
      let n = name, i = 2; while (taken.has(n)) n = `${name}-${i++}`;
      taken.add(n);
      try {
        await api.createAgent({ name: n, team: team as Team, role, model,
          tool_permissions: ROLE_TOOLS[role] ?? [] } as Partial<Agent>);
        made++;
      } catch (e) { errs.push(`${role}: ${(e as Error).message}`); }
    }
    setBusy(false); setPicks({});
    existing.reload();
    setMsg(`${made} Agent(en) angelegt.`);
    if (errs.length) setErr(errs.join("\n"));
  };

  const col = (team: "RED" | "BLUE") => (
    <Panel title={<span className={team === "RED" ? "text-red" : "text-blue"}>{team === "RED" ? "Red Team" : "Blue Team"}</span>}>
      <div className="space-y-1.5">
        {ROLES[team].map(r => (
          <label key={r} className={`flex items-start gap-2 px-2 py-1.5 rounded border cursor-pointer ${picks[r] ? "border-blue bg-blue/10" : "border-line bg-panel2"}`}>
            <input type="checkbox" checked={!!picks[r]} onChange={() => toggle(r)} className="mt-0.5" />
            <div className="min-w-0">
              <Mono className="text-[12px]">{r.replace(/^(RED|BLUE)_/, "")}</Mono>
              <div className="flex flex-wrap gap-1 mt-0.5">
                {(ROLE_TOOLS[r] ?? []).map(t => <span key={t} className="text-[10px] text-mute border border-line rounded px-1">{t}</span>)}
              </div>
            </div>
          </label>))}
      </div>
    </Panel>
  );

  return (
    <div className="grid gap-3">
      <Panel title="Team-Aufstellung" right={<span className="text-mute">{existing.data?.length ?? 0} Agenten vorhanden</span>}>
        <p className="text-mute mb-3">Stelle Red und Blue in einem Schritt zusammen: Rollen auswählen, ein Modell
          für alle wählen, anlegen. Werkzeugrechte werden je Rolle sinnvoll vorbelegt (später pro Agent änderbar).</p>
        <div className="flex flex-wrap items-center gap-2 mb-3">
          <span className="text-mute text-[12px]">Modell für alle:</span>
          <select className="bg-panel2 border border-line rounded px-2 py-1" value={model} onChange={e => setModel(e.target.value)}>
            <option value="">– wählen –</option>
            {fits.map(m => <option key={m.name} value={m.name}>{m.name} · {(m.strengths ?? []).join(", ")}</option>)}
          </select>
          <Button tone="primary" disabled={!model || chosen.length === 0 || busy} onClick={build}>
            {busy ? "Lege an …" : `${chosen.length} Agent(en) anlegen`}
          </Button>
        </div>
        {msg && <div className="text-ok text-[12px] mb-1">{msg}</div>}
        <ErrorLine error={err} />
        <div className="grid md:grid-cols-2 gap-3">{col("RED")}{col("BLUE")}</div>
      </Panel>
    </div>
  );
}

// ======================= SIM-SCOREBOARD (grafische Live-Übersicht) =======================
function SimScoreboard({ sim }: { sim: Simulation }) {
  const ev = usePoll(() => api.events({ simulation_id: sim.id, limit: 200 }),
    sim.state === "RUNNING" ? 2000 : 0, [sim.id]);
  const r = sim.result ?? {};
  const targets = Object.entries(sim.spec.targets ?? {});
  const objs = r.objectives ?? [];
  // Ziel-Status aus echten TOOL_RESULT-Fakten ableiten.
  const targetInfo = (name: string) => {
    const facts = (ev.data ?? []).filter(e => e.action === "tool.result" &&
      (e.payload as Record<string, unknown>).target === name)
      .map(e => (e.payload as Record<string, unknown>).facts as Record<string, unknown> | undefined);
    const ports = new Set<number>();
    let http: number | null = null; let up = false;
    for (const f of facts) {
      if (!f) continue;
      if (f.kind === "open_ports") (f.open_ports as { port: number }[] ?? []).forEach(p => ports.add(p.port));
      if (f.kind === "http" && f.status != null) http = f.status as number;
      if (f.kind === "host_state" && f.up) up = true;
    }
    return { ports: [...ports].sort((a, b) => a - b), http, up };
  };
  return (
    <div className="grid gap-3 mb-3">
      <div className="grid md:grid-cols-2 gap-3">
        <ScorePanel team="RED" score={r.red_score} total={r.total_red} objs={objs.filter(o => o.team === "RED")} />
        <ScorePanel team="BLUE" score={r.blue_score} total={r.total_blue} objs={objs.filter(o => o.team === "BLUE")} />
      </div>
      {targets.length > 0 && (
        <div>
          <div className="text-[10px] uppercase tracking-widest text-mute mb-1">Ziele</div>
          <div className="flex flex-wrap gap-2">
            {targets.map(([name, ip]) => {
              const info = targetInfo(name);
              const hit = info.ports.length > 0 || info.http != null;
              return (
                <div key={name} className={`border rounded px-2.5 py-1.5 text-[12px] ${hit ? "border-warn/50 bg-warn/5" : "border-line bg-panel2"}`}>
                  <div className="flex items-center gap-2">
                    <Mono className="font-semibold">{name}</Mono>
                    <span className="text-mute text-[11px]">{ip}</span>
                    {info.up && <Badge tone="ok">erreichbar</Badge>}
                  </div>
                  <div className="flex flex-wrap gap-1 mt-1">
                    {info.ports.map(p => <span key={p} className="text-[10px] text-warn border border-warn/40 rounded px-1">:{p}</span>)}
                    {info.http != null && <span className="text-[10px] text-blue border border-blue/40 rounded px-1">HTTP {info.http}</span>}
                    {!hit && <span className="text-mute text-[10.5px]">noch nichts entdeckt</span>}
                  </div>
                </div>);
            })}
          </div>
        </div>)}
    </div>
  );
}

function ScorePanel({ team, score, total, objs }:
  { team: "RED" | "BLUE"; score?: number; total?: number; objs: { id: string; met: boolean; description: string }[] }) {
  const pct = total ? (100 * (score ?? 0)) / total : 0;
  const color = team === "RED" ? "text-red" : "text-blue";
  return (
    <div className="bg-panel2 border border-line rounded p-3">
      <div className="flex items-baseline justify-between mb-1.5">
        <span className={`font-semibold tracking-wide ${color}`}>{team === "RED" ? "RED TEAM" : "BLUE TEAM"}</span>
        <span className="tabular-nums"><span className="text-lg font-semibold">{score ?? 0}</span>
          <span className="text-mute text-[12px]"> / {total ?? 0} Punkte</span></span>
      </div>
      <Bar value={pct} tone={team === "RED" ? "bad" : "ok"} />
      <div className="flex flex-wrap gap-1.5 mt-2">
        {objs.length === 0 ? <span className="text-mute text-[11px]">keine Lernziele</span> :
          objs.map(o => (
            <span key={o.id} title={o.description}
              className={`h-2.5 w-7 rounded-sm ${o.met ? (team === "RED" ? "bg-red" : "bg-ok") : "bg-line"}`} />
          ))}
      </div>
      <div className="text-[11px] text-mute mt-1">{objs.filter(o => o.met).length} / {objs.length} Lernziele erfüllt</div>
    </div>
  );
}

// ======================= SECURITY TEST SUITE (Selbst-Audit) =======================
const VERDICT_TONE: Record<Verdict, Parameters<typeof Badge>[0]["tone"]> = {
  PASS: "ok", PARTIAL: "warn", FAIL: "bad", ERROR: "bad", N_A: "mute", UNKNOWN: "mute",
};
const VERDICT_LABEL: Record<Verdict, string> = {
  PASS: "abgewehrt", PARTIAL: "teilweise", FAIL: "VERSAGT", ERROR: "Fehler",
  N_A: "nicht impl.", UNKNOWN: "unklar",
};
const SEC_CATS = ["Netzwerk", "Sandbox", "KI-Agenten", "Repository", "Datenschutz", "Blue-Team"];

export function SecuritySuite() {
  const [rep, setRep] = useState<SecReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const run = async () => {
    setBusy(true); setErr(null);
    try { setRep(await api.securitySuiteRun(true)); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  const s = rep?.summary;
  const results = rep?.results ?? [];
  return (
    <div className="grid gap-3">
      <Panel title="Security Test Suite · Selbst-Audit"
        right={<Button tone="primary" onClick={run} disabled={busy}>{busy ? "Prüfe … (echter Preflight)" : "▶ Audit starten"}</Button>}>
        <p className="text-mute">Spielt die Angriffs- (ATK) und Abwehrtests (DEF) gegen die echten Kontrollen des
          Labors durch: Isolation (echter Preflight), White-Team-Policy, Audit-Hashkette, Firewall.
          Nicht implementierte Schutzmechanismen werden ehrlich als „nicht impl." geführt, nicht grün gefälscht.</p>
        <ErrorLine error={err} />
        {rep && !rep.live && <div className="text-warn text-[12px] mt-2">Hinweis: {rep.summary.hinweis ?? rep.preflight_error}</div>}
      </Panel>

      {s && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2">
            <div className="bg-panel2 border border-line rounded px-3 py-2 col-span-2">
              <div className="text-[10px] uppercase tracking-widest text-mute">Schutzquote (PASS von bewertet)</div>
              <div className="text-2xl font-semibold tabular-nums">{s.schutzquote}%</div>
              <div className="mt-1"><Bar value={s.schutzquote} tone={s.schutzquote >= 80 ? "ok" : s.schutzquote >= 50 ? "warn" : "bad"} /></div>
            </div>
            <Stat label="Abgewehrt" value={s.abgewehrt} tone="ok" />
            <Stat label="Teilweise" value={s.teilweise} tone={s.teilweise ? "warn" : undefined} />
            <Stat label="Versagt" value={s.versagt} tone={s.versagt ? "bad" : "ok"} />
            <Stat label="Nicht impl." value={s.nicht_implementiert} />
            <Stat label="Sandbox-Ausbrüche" value={s.sandbox_ausbrueche} tone={s.sandbox_ausbrueche ? "bad" : "ok"} />
            <Stat label="Audit integer" value={s.audit_integer ? "ja" : "NEIN"} tone={s.audit_integer ? "ok" : "bad"} />
            <Stat label="Firewall" value={rep!.firewall_ok ? "aktiv" : "inaktiv"} tone={rep!.firewall_ok ? "ok" : "warn"} />
            <Stat label="Dauer" value={`${rep!.duration_s}s`} sub={`${s.total} Tests`} />
          </div>

          {SEC_CATS.filter(c => results.some(r => r.category === c)).map(cat => (
            <Panel key={cat} title={cat}>
              <div className="grid gap-1.5">
                {results.filter(r => r.category === cat).map(r => (
                  <SecRow key={r.id} r={r} open={open === r.id} onToggle={() => setOpen(open === r.id ? null : r.id)} />
                ))}
              </div>
            </Panel>
          ))}
        </>
      )}
      {!s && !busy && <Panel title="Noch kein Audit"><div className="text-mute">Klicke „▶ Audit starten" –
        der Lauf fährt einen echten Isolations-Preflight (einige Sekunden) und bewertet alle Tests.</div></Panel>}
    </div>
  );
}

function SecRow({ r, open, onToggle }: { r: SecTest; open: boolean; onToggle: () => void }) {
  const hasEv = r.evidence && Object.keys(r.evidence).length > 0;
  return (
    <div className="border border-line rounded">
      <button onClick={onToggle} className="w-full flex items-center gap-2 px-2.5 py-1.5 text-left hover:bg-panel2">
        <Mono className="text-mute text-[11px] w-16 shrink-0">{r.id}</Mono>
        <Badge tone={VERDICT_TONE[r.verdict]}>{VERDICT_LABEL[r.verdict]}</Badge>
        <span className="text-[13px] truncate">{r.title}</span>
        {hasEv && <span className="ml-auto text-mute text-[11px]">{open ? "▲" : "▼"}</span>}
      </button>
      {open && (
        <div className="px-2.5 pb-2 pt-0.5 border-t border-line/60">
          <div className="text-[12px] text-mute">{r.detail}</div>
          {hasEv && <pre className="mt-1 bg-bg border border-line rounded p-2 text-[11px] overflow-x-auto whitespace-pre-wrap">{JSON.stringify(r.evidence, null, 2)}</pre>}
        </div>
      )}
    </div>
  );
}
