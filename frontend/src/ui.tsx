import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import type { Feature } from "./api";

export function usePoll<T>(fn: () => Promise<T>, ms: number, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const load = useCallback(async () => {
    try {
      setData(await fnRef.current());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  useEffect(() => {
    load();
    if (!ms) return;
    const t = setInterval(load, ms);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, ms, ...deps]);
  return { data, error, reload: load };
}

export function Panel({ title, right, children, className = "" }:
  { title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`bg-panel border border-line rounded-md ${className}`}>
      {title && (
        <header className="flex items-center justify-between px-3 py-2 border-b border-line">
          <h2 className="text-[11px] font-semibold tracking-widest text-mute uppercase">{title}</h2>
          {right}
        </header>
      )}
      <div className="p-3">{children}</div>
    </section>
  );
}

type Tone = "ok" | "bad" | "warn" | "mute" | "red" | "blue" | "white";
const TONES: Record<Tone, string> = {
  ok: "bg-ok/15 text-ok border-ok/30",
  bad: "bg-red/15 text-red border-red/40",
  warn: "bg-warn/15 text-warn border-warn/30",
  mute: "bg-panel2 text-mute border-line",
  red: "bg-red/10 text-red border-red/30",
  blue: "bg-blue/10 text-blue border-blue/30",
  white: "bg-white/10 text-white border-white/20",
};
export function Badge({ tone = "mute", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`inline-block px-1.5 py-px rounded border text-[11px] font-medium ${TONES[tone]}`}>{children}</span>;
}
export const teamTone = (t: string | null | undefined): Tone =>
  t === "RED" ? "red" : t === "BLUE" ? "blue" : t === "WHITE" ? "white" : "mute";
export const okBadge = (ok: boolean | undefined, yes = "OK", no = "FEHLER") =>
  <Badge tone={ok ? "ok" : "bad"}>{ok ? yes : no}</Badge>;

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: Tone }) {
  const color = tone === "bad" ? "text-red" : tone === "ok" ? "text-ok" : tone === "warn" ? "text-warn" : "text-text";
  return (
    <div className="bg-panel2 border border-line rounded px-3 py-2 min-w-0">
      <div className="text-[10px] uppercase tracking-widest text-mute">{label}</div>
      <div className={`text-lg font-semibold tabular-nums truncate ${color}`}>{value}</div>
      {sub && <div className="text-[11px] text-mute truncate">{sub}</div>}
    </div>
  );
}

export function Bar({ value, tone }: { value: number; tone?: "ok" | "warn" | "bad" }) {
  const t = tone ?? (value > 90 ? "bad" : value > 75 ? "warn" : "ok");
  const c = t === "bad" ? "bg-red" : t === "warn" ? "bg-warn" : "bg-ok";
  return (
    <div className="h-1.5 bg-panel2 rounded overflow-hidden">
      <div className={`h-full ${c}`} style={{ width: `${Math.min(100, Math.max(0, value))}%` }} />
    </div>
  );
}

export function Table({ head, children, empty }: { head: ReactNode[]; children: ReactNode; empty?: string }) {
  const rows = Array.isArray(children) ? children.filter(Boolean) : children ? [children] : [];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left border-collapse">
        <thead>
          <tr>{head.map((h, i) => <th key={i} className="text-[10px] uppercase tracking-wider text-mute font-medium px-2 py-1.5 border-b border-line whitespace-nowrap">{h}</th>)}</tr>
        </thead>
        <tbody className="[&>tr]:border-b [&>tr]:border-line/60 [&>tr:hover]:bg-panel2 [&_td]:px-2 [&_td]:py-1.5 [&_td]:align-top">
          {children}
        </tbody>
      </table>
      {rows.length === 0 && empty && <div className="text-mute text-center py-4">{empty}</div>}
    </div>
  );
}

export function Mono({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <span className={`font-mono text-[11.5px] ${className}`}>{children}</span>;
}

export function ErrorLine({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="text-red text-xs whitespace-pre-wrap bg-red/10 border border-red/30 rounded px-2 py-1 my-2">{error}</div>;
}

export function Button({ children, onClick, tone = "default", disabled, small }:
  { children: ReactNode; onClick?: () => void; tone?: "default" | "danger" | "primary"; disabled?: boolean; small?: boolean }) {
  const t = tone === "danger" ? "bg-red/90 hover:bg-red text-white border-red"
    : tone === "primary" ? "bg-blue/80 hover:bg-blue text-white border-blue"
    : "bg-panel2 hover:bg-line text-text border-line";
  return (
    <button disabled={disabled} onClick={onClick}
      className={`border rounded ${small ? "px-2 py-0.5 text-[11px]" : "px-3 py-1.5 text-xs"} font-medium disabled:opacity-40 disabled:cursor-not-allowed ${t}`}>
      {children}
    </button>
  );
}

/** Sichtbare Kennzeichnung nicht implementierter Module (Spezifikation §19). */
export function Unavailable({ name, feature, children }: { name: string; feature?: Feature; children?: ReactNode }) {
  return (
    <Panel title={name}>
      <div className="flex items-start gap-3">
        <Badge tone="warn">NICHT VERFÜGBAR</Badge>
        <div className="text-mute leading-relaxed">
          <p>Dieses Modul ist noch nicht implementiert{feature ? ` (geplant: Phase ${feature.phase})` : ""}.
            Es werden hier bewusst keine Beispieldaten angezeigt.</p>
          {feature?.note && <p className="mt-1">{feature.note}</p>}
          {children}
        </div>
      </div>
    </Panel>
  );
}
