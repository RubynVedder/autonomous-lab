import { useEffect, useState } from "react";
import { api } from "./api";
import {
  AgentRegistry, AuditLogs, CommandCenter, EventTimeline, KaliToolRegistry, LiveSimulation,
  ModelRegistry, PerformanceAnalytics, RepositoryManager, SandboxControl, ScenarioBuilder,
  SecuritySuite, SystemSettings, TeamBuilder, TeamPage, WhiteTeam,
} from "./pages";

function BrandMark() {
  return (
    <svg width="30" height="30" viewBox="0 0 48 48" className="shrink-0" aria-hidden>
      <rect x="1" y="1" width="46" height="46" rx="11" fill="#0b1220" stroke="#1f2a3a" />
      <circle cx="24" cy="24" r="14" fill="none" stroke="#1f6feb" strokeWidth="1.5" opacity="0.5" />
      <circle cx="24" cy="24" r="8.5" fill="none" stroke="#1f6feb" strokeWidth="1.5" opacity="0.8" />
      <circle cx="24" cy="24" r="2.6" fill="#1f6feb" />
      <circle cx="35" cy="14" r="2.6" fill="#f85149" />
      <circle cx="13" cy="34" r="2.6" fill="#1f6feb" />
      <path d="M24 24 L35 14 M24 24 L13 34" stroke="#2a3a52" strokeWidth="1.2" />
    </svg>
  );
}
import { Badge, Button, ErrorLine, Unavailable, usePoll } from "./ui";

const NAV: { id: string; label: string; feature?: string }[] = [
  { id: "command", label: "Command Center" },
  { id: "live", label: "Live Simulation", feature: "simulation_engine" },
  { id: "red", label: "Red Team" },
  { id: "blue", label: "Blue Team" },
  { id: "white", label: "White Team" },
  { id: "agents", label: "Agent Registry" },
  { id: "teambuilder", label: "Team-Aufstellung" },
  { id: "models", label: "Model Registry" },
  { id: "tools", label: "Kali Tool Registry", feature: "kali_tools" },
  { id: "repos", label: "Repository Manager", feature: "repository_manager" },
  { id: "sandbox", label: "Sandbox Control" },
  { id: "security", label: "Security Test Suite" },
  { id: "scenario", label: "Scenario Builder", feature: "scenario_builder" },
  { id: "events", label: "Event Timeline" },
  { id: "analytics", label: "Performance Analytics", feature: "performance_engine" },
  { id: "audit", label: "Audit Logs" },
  { id: "settings", label: "System Settings" },
];

function useHashRoute(): [string, (id: string) => void] {
  const get = () => window.location.hash.replace(/^#\/?/, "") || "command";
  const [r, setR] = useState(get);
  useEffect(() => {
    const f = () => setR(get());
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);
  return [r, (id) => { window.location.hash = `/${id}`; }];
}

export default function App() {
  const [route, go] = useHashRoute();
  const health = usePoll(api.health, 3000);
  const features = usePoll(api.features, 0);
  const h = health.data;
  const f = features.data;
  const emergency = h?.emergency_stop;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const stop = async () => {
    if (!confirm("NOT-AUS auslösen?\n\nModellaufrufe werden abgebrochen, alle Lab-Container beendet, die Firewall dicht gemacht.")) return;
    setBusy(true); setErr(null);
    try { await api.emergencyStop(); } catch (e) { setErr((e as Error).message); }
    setBusy(false); health.reload();
  };
  const reset = async () => {
    setBusy(true); setErr(null);
    try { await api.emergencyReset(); } catch (e) { setErr((e as Error).message); }
    setBusy(false); health.reload();
  };

  const nav = NAV.find(n => n.id === route) ?? NAV[0];
  const unavailable = nav.feature && f?.[nav.feature]?.status !== "available";

  return (
    <div className="min-h-screen flex">
      <aside className="w-64 shrink-0 bg-panel border-r border-line flex flex-col">
        <div className="px-4 py-3 border-b border-line flex items-center gap-2.5">
          <BrandMark />
          <div className="min-w-0">
            <div className="font-bold tracking-[0.18em] text-[13px] leading-tight">AUTONOMOUS LAB</div>
            <div className="text-[10px] text-blue tracking-wider">by Rubyn AI</div>
          </div>
        </div>
        <nav className="flex-1 py-2 overflow-y-auto overflow-x-hidden">
          {NAV.map((n, i) => {
            const na = n.feature && f?.[n.feature]?.status !== "available";
            const color = n.id === "red" ? "text-red" : n.id === "blue" ? "text-blue" : n.id === "white" ? "text-white" : "";
            return (
              <button key={n.id} onClick={() => go(n.id)}
                className={`w-full text-left px-4 py-1.5 flex items-center gap-2 border-l-2 ${route === n.id ? "bg-panel2 border-blue" : "border-transparent hover:bg-panel2"} ${na ? "text-mute" : ""}`}>
                <span className="text-[10px] text-mute w-4 tabular-nums">{i + 1}</span>
                <span className={`flex-1 whitespace-nowrap ${na ? "" : color}`}>{n.label}</span>
                {na && <span className="text-[9px] text-mute border border-line rounded px-1">n.v.</span>}
              </button>);
          })}
        </nav>
        <div className="px-4 py-2 border-t border-line text-[10px] text-mute">v{h?.version ?? "…"} · nur 127.0.0.1</div>
      </aside>

      <main className="flex-1 min-w-0 flex flex-col">
        <header className="h-12 shrink-0 border-b border-line bg-panel flex items-center gap-3 px-4">
          <h1 className="text-[13px] font-semibold tracking-wider uppercase">{nav.label}</h1>
          <div className="flex items-center gap-1.5 ml-4">
            <Badge tone={h?.database.ok ? "ok" : "bad"}>DB</Badge>
            <Badge tone={h?.ollama.ok ? "ok" : "bad"}>OLLAMA</Badge>
            <Badge tone={h?.redis.ok ? "ok" : "bad"}>REDIS</Badge>
            <Badge tone={h?.scheduler.halted ? "bad" : "ok"}>SCHEDULER</Badge>
          </div>
          {health.error && <span className="text-red text-xs">Control Plane nicht erreichbar</span>}
          <div className="ml-auto flex items-center gap-2">
            {emergency
              ? <Button onClick={reset} disabled={busy}>{busy ? "Prüfe Sicherheit …" : "Freigeben (mit Sicherheitsprüfung)"}</Button>
              : null}
            <button onClick={stop} disabled={busy}
              className="bg-red hover:brightness-110 text-white font-bold tracking-widest text-xs px-4 py-2 rounded border border-red disabled:opacity-50">
              ■ EMERGENCY STOP
            </button>
          </div>
        </header>
        {emergency && (
          <div className="bg-red/15 border-b border-red/40 text-red px-4 py-2 text-xs font-semibold tracking-wide">
            EMERGENCY STOP AKTIV seit {new Date(emergency.since).toLocaleString("de-DE")} — keine Agentenaktionen, Lab-Container beendet, Firewall im Lockdown.
          </div>
        )}
        <div className="px-4"><ErrorLine error={err} /></div>
        <div className="p-4 overflow-y-auto">
          {unavailable ? <Unavailable name={nav.label} feature={f?.[nav.feature!]} /> :
            route === "command" ? <CommandCenter health={h} /> :
            route === "live" ? <LiveSimulation /> :
            route === "scenario" ? <ScenarioBuilder /> :
            route === "red" ? <TeamPage team="RED" features={f} /> :
            route === "blue" ? <TeamPage team="BLUE" features={f} /> :
            route === "white" ? <WhiteTeam /> :
            route === "agents" ? <AgentRegistry /> :
            route === "teambuilder" ? <TeamBuilder /> :
            route === "models" ? <ModelRegistry /> :
            route === "tools" ? <KaliToolRegistry /> :
            route === "repos" ? <RepositoryManager /> :
            route === "sandbox" ? <SandboxControl /> :
            route === "security" ? <SecuritySuite /> :
            route === "events" ? <EventTimeline /> :
            route === "analytics" ? <PerformanceAnalytics /> :
            route === "audit" ? <AuditLogs /> :
            route === "settings" ? <SystemSettings features={f} health={h} /> :
            <CommandCenter health={h} />}
        </div>
      </main>
    </div>
  );
}
