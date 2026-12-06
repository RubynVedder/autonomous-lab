"""FastAPI Control Plane (Phase 2: Kern, Phase 3: Sandbox)."""
import asyncio
import hmac
import ipaddress
import json
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi import Path as PathParam
from sqlalchemy import Integer, func, select, text

from . import __version__, sysinfo
from .agents import AgentService, Conflict, NotFound
from fastapi.staticfiles import StaticFiles

from .config import ROOT, Settings, get_settings
from .correlation import Correlator
from .db import init_db, make_engine, make_sessionmaker
from .domain import EventType, Team
from .events import EventStore, verify_anchors, write_anchor
from .features import FEATURES
from .model_hints import model_strengths
from .models import ModelCallStat, SystemState
from .ollama import OllamaClient, OllamaError, OllamaUnavailable
from .repository import Conflict as RepoConflict
from .repository import NotFound as RepoNotFound
from .repository import RepoError, RepositoryManager
from .scanners import depscan
from .scheduler import ModelRejected, ModelScheduler, SchedulerHalted
from .security_suite import SecuritySuite
from .sandbox.manager import PreflightFailed, SandboxError, SandboxManager
from .schemas import (AgentCreate, AgentOut, AgentUpdate, AutorunIn, EventOut, ModelCallRequest,
                      RepoDiscover, RepoScanIn, RepoStateReason, SimulationCreate,
                      SimulationSandboxStart, SimulationToolRun, StatusChange, ToolPreviewIn)
from .analytics.performance import PerformanceEngine
from .simulation import scenarios
from .simulation.engine import Conflict as SimConflict
from .simulation.engine import NotFound as SimNotFound
from .simulation.engine import SimulationEngine, SimulationError
from .simulation.orchestrator import RedBlueOrchestrator
from .tools import registry as tool_registry
from .tools.executor import SimContext, ToolExecutor

EMERGENCY_KEY = "emergency_stop"
SIM_ID = PathParam(pattern=r"^[a-z0-9][a-z0-9-]{3,62}$")


class Lab:
    """Hält alle Dienste einer laufenden Control Plane."""

    def __init__(self, settings: Settings, ollama: OllamaClient | None = None,
                 sandbox: SandboxManager | None = None, sandbox_factory=None):
        self.settings = settings
        self.engine = make_engine(settings.db_url())
        init_db(self.engine)
        self.sm = make_sessionmaker(self.engine)
        self.events = EventStore(self.sm)
        self.agents = AgentService(self.sm, self.events)
        self.ollama = ollama or OllamaClient(settings.ollama_url)
        self.scheduler = ModelScheduler(
            self.ollama, self.events, self.sm, concurrency=settings.scheduler_concurrency,
            default_timeout=settings.scheduler_default_timeout_s,
            max_model_bytes=settings.max_model_bytes)
        # Wichtig: Sandbox VOR den abhängigen Diensten festlegen, damit Executor und
        # Simulations-Engine dieselbe Instanz nutzen (Tests reichen hier eine Fake-Sandbox herein).
        self.sandbox = (sandbox or (sandbox_factory(self.events) if sandbox_factory else None)
                        or SandboxManager(self.events, runtime=settings.container_runtime,
                                          apparmor=settings.apparmor_profile))
        self.repos = RepositoryManager(self.sm, self.events)
        self.tool_executor = ToolExecutor(self.events, self.sandbox, self.agents,
                                          rate_max=settings.tool_rate_max,
                                          rate_window_s=settings.tool_rate_window_s)
        self.simulation = SimulationEngine(self.sm, self.events, self.sandbox, self.agents,
                                           self.tool_executor)
        self.orchestrator = RedBlueOrchestrator(self.simulation, self._model_fn)
        self.performance = PerformanceEngine(self.sm, self.events, self.simulation)
        self.correlator = Correlator(self.events)
        self.security = SecuritySuite(self.sandbox, self.events, self.agents, self.repos,
                                      tool_executor=self.tool_executor, correlator=self.correlator)
        self.autoruns: dict[str, object] = {}        # sim_id → laufender autorun-Task
        self.anchor_path = settings.data_dir / "event-anchors.jsonl"

    async def _model_fn(self, model: str, messages: list, agent, sim_id: str) -> str:
        """Modellaufruf für einen Agenten – immer über den Scheduler (GPU-Queue, Not-Aus-fähig)."""
        res = await self.scheduler.submit(
            model, messages, priority=4, agent_id=agent.id, team=agent.team,
            simulation_id=sim_id, fmt="json", think=False,
            timeout=min(float(agent.time_budget_s), 180.0))
        return res.content

    # Not-Aus-Zustand liegt in der DB → überlebt Neustarts der Control Plane.
    def emergency_state(self) -> dict | None:
        with self.sm() as s:
            st = s.get(SystemState, EMERGENCY_KEY)
            return st.value if st and st.value.get("active") else None

    def set_emergency_state(self, value: dict | None) -> None:
        with self.sm() as s, s.begin():
            st = s.get(SystemState, EMERGENCY_KEY)
            if st is None:
                s.add(SystemState(key=EMERGENCY_KEY, value=value or {"active": False}))
            else:
                st.value = value or {"active": False}

    def anchor(self, reason: str) -> dict:
        return write_anchor(self.events, self.anchor_path, reason)


def lab(request: Request) -> Lab:
    return request.app.state.lab


def _is_loopback(host: str) -> bool:
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def create_app(settings: Settings | None = None, ollama: OllamaClient | None = None,
               sandbox_factory=None) -> FastAPI:
    settings = settings or get_settings()
    # Sicherheitsschutz: ohne Token darf die API nie an eine Nicht-Loopback-Adresse gebunden werden.
    if not settings.api_token and not _is_loopback(settings.api_host):
        raise RuntimeError(
            f"API-Host '{settings.api_host}' ist nicht Loopback und es ist kein AL_API_TOKEN gesetzt. "
            "Bitte AL_API_TOKEN setzen oder auf 127.0.0.1 binden (sonst wäre die API ungeschützt erreichbar).")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        L = Lab(settings, ollama, sandbox_factory=sandbox_factory)
        app.state.lab = L
        L.scheduler.start()
        L.events.append(EventType.SYSTEM_EVENT, "control_plane.started", payload={"version": __version__})
        if L.emergency_state():
            L.scheduler.halt("EMERGENCY_STOP aktiv (aus der Zeit vor dem Neustart)")
        L.anchor("start")
        yield
        await L.scheduler.stop()
        L.events.append(EventType.SYSTEM_EVENT, "control_plane.stopped")
        L.anchor("stop")
        L.engine.dispose()

    app = FastAPI(title="AUTONOMOUS LAB Control Plane", version=__version__, lifespan=lifespan)

    # Optionales Zugriffstoken: jede /api-Anfrage außer /api/health braucht 'Authorization: Bearer <token>'.
    if settings.api_token:
        from starlette.responses import JSONResponse

        @app.middleware("http")
        async def _require_token(request: Request, call_next):
            path = request.url.path
            if path.startswith("/api") and path != "/api/health":
                auth = request.headers.get("authorization", "")
                token = auth[7:] if auth[:7].lower() == "bearer " else ""
                if not (token and hmac.compare_digest(token, settings.api_token)):
                    return JSONResponse({"detail": "Nicht autorisiert (Token fehlt oder falsch)"},
                                        status_code=401)
            return await call_next(request)

    r = APIRouter(prefix="/api")

    # ---------------- System ----------------
    @r.get("/health")
    async def health(L: Lab = Depends(lab)):
        out = {"version": __version__}
        try:
            with L.engine.connect() as c:
                c.execute(text("SELECT 1"))
            out["database"] = {"ok": True, "dialect": L.engine.dialect.name}
        except Exception as e:  # noqa: BLE001
            out["database"] = {"ok": False, "error": str(e)[:300]}
        try:
            out["ollama"] = {"ok": True, "version": await L.ollama.version()}
        except OllamaError as e:
            out["ollama"] = {"ok": False, "error": str(e)[:300]}
        out["redis"] = await asyncio.to_thread(_redis_ping, L.settings.redis_url)
        out["scheduler"] = L.scheduler.status()
        out["emergency_stop"] = L.emergency_state()
        out["ok"] = out["database"]["ok"] and out["ollama"]["ok"] and not L.scheduler.halted
        return out

    @r.get("/system/resources")
    async def resources():
        return await asyncio.to_thread(sysinfo.snapshot)

    @r.get("/live/agents")
    async def live_agents(L: Lab = Depends(lab)):
        """Echter Live-Verbrauch der aktuell laufenden Agenten-Container (leer, wenn keine Sim läuft)."""
        try:
            return await asyncio.to_thread(L.sandbox.live_agent_stats)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, str(e)[:200])

    @r.get("/features")
    def features():
        return FEATURES

    # ---------------- Agenten ----------------
    @r.get("/agents", response_model=list[AgentOut])
    def list_agents(team: Team | None = None, L: Lab = Depends(lab)):
        return L.agents.list(team.value if team else None)

    @r.post("/agents", response_model=AgentOut, status_code=201)
    async def create_agent(data: AgentCreate, L: Lab = Depends(lab)):
        try:
            await L.scheduler.check_model(data.model)
        except ModelRejected as e:
            raise HTTPException(422, str(e))
        except OllamaUnavailable as e:
            raise HTTPException(503, str(e))
        try:
            return await asyncio.to_thread(L.agents.create, data)
        except Conflict as e:
            raise HTTPException(409, str(e))

    @r.get("/agents/{agent_id}", response_model=AgentOut)
    def get_agent(agent_id: str, L: Lab = Depends(lab)):
        try:
            return L.agents.get(agent_id)
        except NotFound:
            raise HTTPException(404, "Agent nicht gefunden")

    @r.patch("/agents/{agent_id}", response_model=AgentOut)
    async def update_agent(agent_id: str, data: AgentUpdate, L: Lab = Depends(lab)):
        if data.model:
            try:
                await L.scheduler.check_model(data.model)
            except ModelRejected as e:
                raise HTTPException(422, str(e))
        try:
            return await asyncio.to_thread(L.agents.update, agent_id, data)
        except NotFound:
            raise HTTPException(404, "Agent nicht gefunden")
        except Conflict as e:
            raise HTTPException(409, str(e))

    @r.post("/agents/{agent_id}/status", response_model=AgentOut)
    def set_status(agent_id: str, data: StatusChange, L: Lab = Depends(lab)):
        try:
            return L.agents.set_status(agent_id, data.status, data.reason)
        except NotFound:
            raise HTTPException(404, "Agent nicht gefunden")
        except Conflict as e:
            raise HTTPException(409, str(e))

    @r.delete("/agents/{agent_id}", status_code=204)
    def delete_agent(agent_id: str, L: Lab = Depends(lab)):
        try:
            L.agents.delete(agent_id)
        except NotFound:
            raise HTTPException(404, "Agent nicht gefunden")
        except Conflict as e:
            raise HTTPException(409, str(e))

    @r.get("/agents/{agent_id}/events", response_model=list[EventOut])
    def agent_events(agent_id: str, after_seq: int = 0, limit: int = Query(200, le=1000),
                     L: Lab = Depends(lab)):
        return L.events.list(agent_id=agent_id, after_seq=after_seq, limit=limit)

    # ---------------- Modelle ----------------
    @r.get("/models")
    async def list_models(L: Lab = Depends(lab)):
        try:
            models = await L.ollama.list_models()
        except OllamaError as e:
            raise HTTPException(503, str(e))
        budget = L.settings.max_model_bytes
        return [{**asdict(m), "fits_gpu_budget": not budget or m.size_bytes <= budget,
                 "strengths": model_strengths(m.name, m.family, m.size_bytes, m.parameter_size)}
                for m in models]

    @r.get("/models/loaded")
    async def loaded_models(L: Lab = Depends(lab)):
        try:
            return await L.ollama.loaded_models()
        except OllamaError as e:
            raise HTTPException(503, str(e))

    @r.get("/models/stats")
    def model_stats(L: Lab = Depends(lab)):
        with L.sm() as s:
            rows = s.execute(select(
                ModelCallStat.model, func.count(), func.sum(func.cast(ModelCallStat.ok, Integer)),
                func.avg(ModelCallStat.duration_ms), func.avg(ModelCallStat.queue_wait_ms),
                func.sum(ModelCallStat.prompt_tokens), func.sum(ModelCallStat.completion_tokens),
            ).group_by(ModelCallStat.model)).all()
        return [{"model": m, "calls": n, "ok": int(ok or 0), "errors": n - int(ok or 0),
                 "avg_duration_ms": round(d or 0, 1), "avg_queue_wait_ms": round(w or 0, 1),
                 "prompt_tokens": int(pt or 0), "completion_tokens": int(ct or 0)}
                for m, n, ok, d, w, pt, ct in rows]

    @r.post("/models/chat")
    async def model_chat(req: ModelCallRequest, L: Lab = Depends(lab)):
        team = None
        if req.agent_id:
            try:
                team = L.agents.get(req.agent_id).team
            except NotFound:
                raise HTTPException(404, "Agent nicht gefunden")
        try:
            res = await L.scheduler.submit(
                req.model, [m.model_dump() for m in req.messages], priority=req.priority,
                agent_id=req.agent_id, team=team, options=req.options, timeout=req.timeout_s)
        except SchedulerHalted as e:
            raise HTTPException(423, f"Not-Aus aktiv: {e}")
        except ModelRejected as e:
            raise HTTPException(422, str(e))
        except OllamaError as e:
            raise HTTPException(502, str(e))
        return asdict(res)

    # ---------------- Scheduler / Not-Aus ----------------
    @r.get("/scheduler")
    async def scheduler_status(L: Lab = Depends(lab)):
        return L.scheduler.status()

    @r.post("/emergency-stop")
    async def emergency_stop(L: Lab = Depends(lab)):
        """Reihenfolge laut Spezifikation §14. Läuft ohne KI und auch, wenn Teile ausfallen."""
        cancelled = L.scheduler.halt("EMERGENCY_STOP durch Benutzer")       # 1. keine neuen Aktionen
        sandbox = await asyncio.to_thread(L.sandbox.emergency_stop)        # 2.–4. Container, Netz, Firewall
        anchor = await asyncio.to_thread(L.anchor, "emergency_stop")       # 5. Ereignisse sichern
        state = {"active": True, "since": anchor["ts"], "cancelled_model_jobs": cancelled, "sandbox": sandbox}
        await asyncio.to_thread(L.set_emergency_state, state)              # 6. Status setzen (dauerhaft)
        return {"state": "EMERGENCY_STOP", **state, "anchor": anchor}

    @r.post("/emergency-stop/reset")
    async def emergency_reset(L: Lab = Depends(lab)):
        """Neustart nur durch Benutzer und nur nach bestandener erneuter Sicherheitsprüfung."""
        if not (L.emergency_state() or L.scheduler.halted):
            raise HTTPException(409, "Kein Not-Aus aktiv")
        report = await asyncio.to_thread(L.events.verify)
        anchors = await asyncio.to_thread(verify_anchors, L.events, L.anchor_path)
        if not report.ok or not anchors["ok"]:
            raise HTTPException(409, f"Neustart verweigert: Ereigniskette defekt "
                                     f"({report.reason or anchors['problems'][:3]})")
        try:
            await asyncio.to_thread(L.sandbox.release_lockdown)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(409, f"Neustart verweigert: Firewall lässt sich nicht freigeben ({e})")
        pre = await asyncio.to_thread(L.sandbox.preflight_simulation)
        if not pre.ok:
            await asyncio.to_thread(L.sandbox.emergency_stop)  # wieder dicht machen
            raise HTTPException(409, {"message": "Neustart verweigert: Sicherheitsprüfung fehlgeschlagen",
                                      "failures": pre.failures()[:20]})
        await asyncio.to_thread(L.set_emergency_state, None)
        L.scheduler.resume()
        return {"state": "RUNNING", "event_chain": asdict(report), "anchors": anchors,
                "preflight": {"ok": pre.ok, "duration_s": pre.duration_s}}

    # ---------------- Sandbox ----------------
    @r.get("/sandbox/status")
    async def sandbox_status(L: Lab = Depends(lab)):
        def collect():
            out = {"emergency_stop": L.emergency_state()}
            fw = L.sandbox.firewall.status()
            out["firewall"] = {**asdict(fw), "ok": fw.ok}
            try:
                out["docker"] = L.sandbox.docker_info()
                out["containers"] = L.sandbox.list_containers()
                out["networks"] = L.sandbox.list_networks()
            except Exception as e:  # noqa: BLE001
                out["docker"] = {"ok": False, "error": str(e)[:300]}
            return out
        return await asyncio.to_thread(collect)

    @r.post("/sandbox/preflight")
    async def sandbox_preflight(zone: str = Query("C", pattern="^[AC]$"), L: Lab = Depends(lab)):
        fn = L.sandbox.preflight_simulation if zone == "C" else L.sandbox.preflight_repository
        rep = await asyncio.to_thread(fn)
        return {"ok": rep.ok, "zone": rep.zone, "duration_s": rep.duration_s, "failures": rep.failures(),
                "report": asdict(rep)}

    @r.post("/sandbox/simulations/{sim_id}/start")
    async def sandbox_start(body: SimulationSandboxStart, sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        if L.emergency_state():
            raise HTTPException(423, "Not-Aus aktiv")
        try:
            agents = [L.agents.get(a) for a in body.agent_ids]
        except NotFound as e:
            raise HTTPException(404, f"Agent nicht gefunden: {e}")
        try:
            return await asyncio.to_thread(L.sandbox.start_simulation_sandbox, sim_id, agents)
        except PreflightFailed as e:
            raise HTTPException(412, {"message": str(e)[:300], "failures": e.report.failures()[:30]})
        except (SandboxError, ValueError) as e:
            raise HTTPException(409, str(e))

    @r.post("/sandbox/simulations/{sim_id}/teardown")
    async def sandbox_teardown(sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        return await asyncio.to_thread(L.sandbox.teardown_simulation, sim_id)

    # ---------------- Werkzeuge (Phase 4) ----------------
    @r.get("/tools")
    def tools_catalog(team: Team | None = None):
        cat = tool_registry.catalog()
        if team:
            cat = [t for t in cat if team.value in t["teams"]]
        return cat

    @r.post("/tools/preview")
    def tool_preview(body: ToolPreviewIn, L: Lab = Depends(lab)):
        """Trockenlauf der White-Team-Policy – zeigt, ob der Aufruf erlaubt wäre, ohne auszuführen."""
        try:
            L.agents.get(body.agent_id)
        except NotFound:
            raise HTTPException(404, "Agent nicht gefunden")
        # Ziele für den Trockenlauf: nur die Namen zählen; Platzhalter-IP genügt zum Prüfen.
        targets = {name: "203.0.113.1" for name in body.targets}
        ctx = SimContext(simulation_id=body.simulation_id or "preview",
                         agent_container="(preview)", targets=targets)
        return L.tool_executor.preview(body.agent_id, body.tool_id, body.params, ctx)

    # ---------------- Repository-Manager (Phase 4) ----------------
    @r.get("/repos")
    def repos_list(state: str | None = None, L: Lab = Depends(lab)):
        return [_repo_out(c) for c in L.repos.list(state)]

    @r.post("/repos", status_code=201)
    def repos_discover(body: RepoDiscover, L: Lab = Depends(lab)):
        try:
            return _repo_out(L.repos.discover(body.url))
        except RepoConflict as e:
            raise HTTPException(409, str(e))
        except RepoError as e:
            raise HTTPException(422, str(e))

    @r.get("/repos/{cand_id}")
    def repos_get(cand_id: str, L: Lab = Depends(lab)):
        try:
            return _repo_out(L.repos.get(cand_id))
        except RepoNotFound:
            raise HTTPException(404, "Repository nicht gefunden")

    @r.post("/repos/{cand_id}/scan")
    def repos_scan(cand_id: str, body: RepoScanIn, L: Lab = Depends(lab)):
        # Mit echten Manifest-Dateien: eingebauter netzfreier Scanner (Zone-B-Prüfung).
        if body.files:
            scan = depscan.scan_manifests(body.files)
        else:
            scan = {"verdict": body.verdict, "scanner": body.scanner or "manuell",
                    "findings": body.findings, "detail": body.detail}
        try:
            return _repo_out(L.repos.record_scan(cand_id, scan))
        except RepoNotFound:
            raise HTTPException(404, "Repository nicht gefunden")
        except RepoConflict as e:
            raise HTTPException(409, str(e))

    # Generische Aktion zuletzt – sonst fängt {action} die Spezialroute /scan ab.
    @r.post("/repos/{cand_id}/{action}")
    def repos_action(cand_id: str, action: str, body: RepoStateReason | None = None,
                     L: Lab = Depends(lab)):
        reason = body.reason if body else ""
        fns = {"fetch": lambda: L.repos.mark_fetched(cand_id),
               "approve": lambda: L.repos.approve(cand_id, reason),
               "reject": lambda: L.repos.reject(cand_id, reason),
               "install": lambda: L.repos.install(cand_id, reason)}
        if action not in fns:
            raise HTTPException(404, f"Unbekannte Aktion '{action}'")
        try:
            return _repo_out(fns[action]())
        except RepoNotFound:
            raise HTTPException(404, "Repository nicht gefunden")
        except RepoConflict as e:
            raise HTTPException(409, str(e))

    # ---------------- Szenarien & Simulationen (Phase 5) ----------------
    @r.get("/scenarios")
    def scenarios_list():
        return scenarios.catalog()

    @r.post("/scenarios/validate")
    def scenarios_validate(body: dict):
        """Prüft ein eigenes Szenario (ohne es zu starten). Gibt {ok, error?, scenario?} zurück."""
        try:
            scen = scenarios.from_dict(body)
            return {"ok": True, "scenario": scen.summary()}
        except scenarios.ScenarioError as e:
            return {"ok": False, "error": str(e)}

    @r.get("/simulations")
    def simulations_list(state: str | None = None, L: Lab = Depends(lab)):
        return [L.simulation.to_dict(s) for s in L.simulation.list(state)]

    @r.post("/simulations", status_code=201)
    def simulation_create(body: SimulationCreate, L: Lab = Depends(lab)):
        try:
            sim = L.simulation.create(scenario_id=body.scenario_id, custom=body.custom,
                                      name=body.name, agent_ids=body.agent_ids)
            return L.simulation.to_dict(sim)
        except NotFound:
            raise HTTPException(404, "Agent nicht gefunden")
        except SimConflict as e:
            raise HTTPException(409, str(e))
        except SimulationError as e:
            raise HTTPException(422, str(e))

    @r.get("/simulations/{sim_id}")
    def simulation_get(sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        try:
            return L.simulation.to_dict(L.simulation.get(sim_id))
        except SimNotFound:
            raise HTTPException(404, "Simulation nicht gefunden")

    @r.post("/simulations/{sim_id}/start")
    async def simulation_start(sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        if L.emergency_state():
            raise HTTPException(423, "Not-Aus aktiv")
        try:
            return await asyncio.to_thread(L.simulation.start, sim_id)
        except SimNotFound:
            raise HTTPException(404, "Simulation nicht gefunden")
        except PreflightFailed as e:
            raise HTTPException(412, {"message": str(e)[:300], "failures": e.report.failures()[:30]})
        except SimConflict as e:
            raise HTTPException(409, str(e))
        except SimulationError as e:
            raise HTTPException(422, str(e))

    @r.post("/simulations/{sim_id}/tool")
    async def simulation_tool(body: SimulationToolRun, sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        if L.emergency_state():
            raise HTTPException(423, "Not-Aus aktiv")
        try:
            out = await asyncio.to_thread(L.simulation.run_tool, sim_id, body.agent_id,
                                          body.tool_id, body.params)
            return asdict(out)
        except SimNotFound:
            raise HTTPException(404, "Simulation nicht gefunden")
        except NotFound:
            raise HTTPException(404, "Agent nicht gefunden")
        except SimConflict as e:
            raise HTTPException(409, str(e))

    @r.post("/simulations/{sim_id}/evaluate")
    async def simulation_evaluate(sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        try:
            return await asyncio.to_thread(L.simulation.evaluate, sim_id)
        except SimNotFound:
            raise HTTPException(404, "Simulation nicht gefunden")

    @r.post("/simulations/{sim_id}/stop")
    async def simulation_stop(sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        try:
            return await asyncio.to_thread(L.simulation.stop, sim_id)
        except SimNotFound:
            raise HTTPException(404, "Simulation nicht gefunden")

    # ---------------- Red vs Blue: autonomer Lauf (Phase 6) ----------------
    @r.post("/simulations/{sim_id}/autorun")
    async def simulation_autorun(body: AutorunIn, sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        if L.emergency_state():
            raise HTTPException(423, "Not-Aus aktiv")
        try:
            sim = L.simulation.get(sim_id)
        except SimNotFound:
            raise HTTPException(404, "Simulation nicht gefunden")
        if sim.state != "RUNNING":
            raise HTTPException(409, f"Simulation ist {sim.state}, autorun nur bei RUNNING")
        old = L.autoruns.get(sim_id)
        if old is not None and not old.done():
            raise HTTPException(409, "autorun läuft bereits für diese Simulation")

        def stop_check() -> bool:
            return bool(L.emergency_state()) or L.scheduler.halted

        task = asyncio.create_task(L.orchestrator.autorun(
            sim_id, max_rounds=body.max_rounds, max_steps=body.max_steps, stop_check=stop_check))
        L.autoruns[sim_id] = task

        def _done(t: asyncio.Task):
            if t.cancelled():
                return
            exc = t.exception()
            if exc:
                L.events.append(EventType.SYSTEM_EVENT, "simulation.autorun_error", simulation_id=sim_id,
                                status="ERROR", payload={"error": str(exc)[:300]})
        task.add_done_callback(_done)
        return {"started": True, "simulation_id": sim_id,
                "max_rounds": body.max_rounds, "max_steps": body.max_steps}

    @r.get("/simulations/{sim_id}/autorun")
    def simulation_autorun_status(sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        t = L.autoruns.get(sim_id)
        running = t is not None and not t.done()
        return {"running": running, "known": t is not None}

    # ---------------- Auswertung (Phase 6) ----------------
    # ---------------- Security Test Suite (Selbst-Audit) ----------------
    @r.post("/security-suite/run")
    async def security_suite_run(live: bool = Query(True), L: Lab = Depends(lab)):
        return await asyncio.to_thread(L.security.run, live=live)

    @r.get("/correlation")
    def correlation(simulation_id: str | None = None, L: Lab = Depends(lab)):
        return L.correlator.analyze(simulation_id=simulation_id)

    @r.get("/analytics/overview")
    def analytics_overview(L: Lab = Depends(lab)):
        return L.performance.overview()

    @r.get("/analytics/simulations/{sim_id}")
    def analytics_simulation(sim_id: str = SIM_ID, L: Lab = Depends(lab)):
        try:
            return L.performance.simulation_report(sim_id)
        except SimNotFound:
            raise HTTPException(404, "Simulation nicht gefunden")

    # ---------------- Ereignisse ----------------
    @r.get("/events", response_model=list[EventOut])
    def list_events(simulation_id: str | None = None, agent_id: str | None = None,
                    type: EventType | None = None, after_seq: int = 0,
                    limit: int = Query(200, le=1000), L: Lab = Depends(lab)):
        return L.events.list(simulation_id=simulation_id, agent_id=agent_id,
                             type=type.value if type else None, after_seq=after_seq, limit=limit)

    @r.get("/events/verify")
    def verify_events(L: Lab = Depends(lab)):
        return {**asdict(L.events.verify()), "anchors": verify_anchors(L.events, L.anchor_path)}

    app.include_router(r)
    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():  # Oberfläche (Phase 7) – gleiche Herkunft, kein CORS nötig
        index_file = dist / "index.html"
        # Ist ein Token gesetzt, reichen wir es der (gleichherkünftigen) Oberfläche über window.__AL_TOKEN__.
        if settings.api_token and index_file.exists():
            from starlette.responses import HTMLResponse
            injected = index_file.read_text().replace(
                "</head>", f"<script>window.__AL_TOKEN__={json.dumps(settings.api_token)};</script></head>", 1)

            @app.get("/", include_in_schema=False)
            @app.get("/index.html", include_in_schema=False)
            async def _index_with_token():
                return HTMLResponse(injected)

        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


def _repo_out(c) -> dict:
    return {"id": c.id, "url": c.url, "name": c.name, "state": c.state, "reason": c.reason,
            "scan": c.scan or {}, "meta": c.meta or {}}


def _redis_ping(url: str) -> dict:
    try:
        import redis
        redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1).ping()
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:200]}
