"""Zentrale GPU-Queue. Alle Modellaufrufe laufen hier durch – nie parallel an der Queue vorbei."""
import asyncio
import hashlib
import itertools
import json
import logging
import time
from dataclasses import dataclass, field

from sqlalchemy.orm import sessionmaker

from .domain import EventType
from .events import EventStore
from .models import ModelCallStat
from .ollama import ChatResult, OllamaClient, OllamaError

log = logging.getLogger(__name__)


class SchedulerError(Exception):
    pass


class SchedulerHalted(SchedulerError):
    """Not-Aus oder Herunterfahren: keine neuen Modellaufrufe."""


class ModelRejected(SchedulerError):
    pass


@dataclass(order=True)
class _Job:
    priority: int
    seq: int
    model: str = field(compare=False)
    messages: list = field(compare=False)
    agent_id: str | None = field(compare=False)
    team: str | None = field(compare=False)
    simulation_id: str | None = field(compare=False)
    options: dict = field(compare=False)
    tools: list | None = field(compare=False)
    fmt: object = field(compare=False)
    think: bool | None = field(compare=False)
    timeout: float = field(compare=False)
    enqueued: float = field(compare=False)
    future: asyncio.Future = field(compare=False)


class ModelScheduler:
    def __init__(self, client: OllamaClient, events: EventStore, sm: sessionmaker, *,
                 concurrency: int = 1, default_timeout: float = 300.0, max_model_bytes: int = 0,
                 model_cache_ttl: float = 30.0):
        if concurrency < 1:
            raise ValueError("concurrency >= 1")
        self.client = client
        self.events = events
        self._sm = sm
        self.concurrency = concurrency
        self.default_timeout = default_timeout
        self.max_model_bytes = max_model_bytes
        self._queue: asyncio.PriorityQueue[_Job] = asyncio.PriorityQueue()
        self._seq = itertools.count()
        self._workers: list[asyncio.Task] = []
        self._halted = False
        self._halt_reason = ""
        self._active: dict[int, _Job] = {}
        self._models: dict[str, int] = {}
        self._models_ts = 0.0
        self._ttl = model_cache_ttl
        self.completed = 0
        self.failed = 0

    # ---------- Lebenszyklus ----------
    def start(self) -> None:
        self._workers = [w for w in self._workers if not w.done()]
        while len(self._workers) < self.concurrency:
            self._workers.append(asyncio.create_task(self._worker(len(self._workers)),
                                                     name=f"al-model-worker-{len(self._workers)}"))

    def ensure_running(self) -> int:
        """Startet abgestürzte Worker neu. Gibt Anzahl neu gestarteter zurück."""
        dead = sum(1 for w in self._workers if w.done())
        if dead or len(self._workers) < self.concurrency:
            self.start()
        return dead

    async def stop(self) -> None:
        for w in self._workers:
            w.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers = []

    def halt(self, reason: str) -> int:
        """Not-Aus: Queue leeren, laufende Aufrufe abbrechen, neue verweigern."""
        self._halted = True
        self._halt_reason = reason
        cancelled = 0
        while not self._queue.empty():
            job = self._queue.get_nowait()
            if not job.future.done():
                job.future.set_exception(SchedulerHalted(reason))
            cancelled += 1
            self._queue.task_done()
        for w in self._workers:
            w.cancel()
        self._workers = []
        for job in list(self._active.values()):
            if not job.future.done():
                job.future.set_exception(SchedulerHalted(reason))
                cancelled += 1
        self._active.clear()
        self.events.append(EventType.SECURITY_EVENT, "scheduler.halted",
                           payload={"reason": reason, "cancelled_jobs": cancelled})
        return cancelled

    def resume(self) -> None:
        self._halted = False
        self._halt_reason = ""
        self.start()
        self.events.append(EventType.SYSTEM_EVENT, "scheduler.resumed")

    @property
    def halted(self) -> bool:
        return self._halted

    def status(self) -> dict:
        return {
            "halted": self._halted,
            "halt_reason": self._halt_reason,
            "concurrency": self.concurrency,
            "workers_alive": sum(1 for w in self._workers if not w.done()),
            "queued": self._queue.qsize(),
            "active": [{"model": j.model, "agent_id": j.agent_id, "priority": j.priority,
                        "running_s": round(time.monotonic() - j.enqueued, 1)}
                       for j in self._active.values()],
            "completed": self.completed,
            "failed": self.failed,
        }

    # ---------- Modellprüfung ----------
    async def _model_size(self, model: str) -> int | None:
        now = time.monotonic()
        if now - self._models_ts > self._ttl or model not in self._models:
            self._models = {m.name: m.size_bytes for m in await self.client.list_models()}
            self._models_ts = now
        if model in self._models:
            return self._models[model]
        if ":" not in model:
            return self._models.get(f"{model}:latest")
        return None

    async def check_model(self, model: str) -> int:
        size = await self._model_size(model)
        if size is None:
            raise ModelRejected(f"Modell '{model}' ist in Ollama nicht vorhanden")
        if self.max_model_bytes and size > self.max_model_bytes:
            raise ModelRejected(f"Modell '{model}' ({size/1e9:.1f} GB) überschreitet GPU-Budget "
                                f"({self.max_model_bytes/1e9:.1f} GB)")
        return size

    # ---------- Aufruf ----------
    async def submit(self, model: str, messages: list[dict], *, priority: int = 5,
                     agent_id: str | None = None, team: str | None = None,
                     simulation_id: str | None = None, options: dict | None = None,
                     tools: list | None = None, fmt=None, think: bool | None = None,
                     timeout: float | None = None) -> ChatResult:
        if self._halted:
            raise SchedulerHalted(self._halt_reason or "Scheduler angehalten")
        await self.check_model(model)
        self.ensure_running()
        fut = asyncio.get_running_loop().create_future()
        job = _Job(priority, next(self._seq), model, messages, agent_id, team, simulation_id,
                   options or {}, tools, fmt, think, timeout or self.default_timeout,
                   time.monotonic(), fut)
        await self._queue.put(job)
        return await fut

    async def _worker(self, idx: int) -> None:
        while True:
            job = await self._queue.get()
            try:
                if job.future.done():  # z. B. vom Aufrufer abgebrochen
                    continue
                await self._run(idx, job)
            finally:
                self._active.pop(idx, None)
                self._queue.task_done()

    async def _run(self, idx: int, job: _Job) -> None:
        self._active[idx] = job
        wait_ms = (time.monotonic() - job.enqueued) * 1000
        t0 = time.monotonic()
        err: str | None = None
        res: ChatResult | None = None
        try:
            res = await asyncio.wait_for(
                self.client.chat(job.model, job.messages, options=job.options, tools=job.tools,
                                 fmt=job.fmt, think=job.think, timeout=job.timeout),
                timeout=job.timeout)
        except TimeoutError:
            err = f"Zeitlimit {job.timeout}s überschritten"
        except asyncio.CancelledError:
            err = "abgebrochen"
            if not job.future.done():
                job.future.set_exception(SchedulerHalted("Modellaufruf abgebrochen"))
            raise
        except OllamaError as e:
            err = str(e)
        except Exception as e:  # noqa: BLE001 – Worker darf nie sterben
            log.exception("Modellaufruf fehlgeschlagen")
            err = f"{type(e).__name__}: {e}"
        finally:
            dur_ms = (time.monotonic() - t0) * 1000
            self._record(job, res, err, wait_ms, dur_ms)
        if not job.future.done():
            if err:
                self.failed += 1
                job.future.set_exception(OllamaError(err))
            else:
                self.completed += 1
                job.future.set_result(res)

    def _record(self, job: _Job, res: ChatResult | None, err: str | None, wait_ms: float, dur_ms: float):
        prompt_hash = hashlib.sha256(json.dumps(job.messages, sort_keys=True).encode()).hexdigest()
        try:
            with self._sm() as s, s.begin():
                s.add(ModelCallStat(model=job.model, agent_id=job.agent_id, ok=err is None, error=err,
                                    queue_wait_ms=wait_ms, duration_ms=dur_ms,
                                    prompt_tokens=res.prompt_tokens if res else None,
                                    completion_tokens=res.completion_tokens if res else None))
            self.events.append(
                EventType.MODEL_CALL, "model.chat", agent_id=job.agent_id, team=job.team,
                simulation_id=job.simulation_id, status="OK" if err is None else "ERROR",
                duration_ms=dur_ms,
                parameters={"model": job.model, "priority": job.priority, "messages": len(job.messages),
                            "prompt_sha256": prompt_hash},
                resources={"queue_wait_ms": round(wait_ms, 1),
                           "prompt_tokens": res.prompt_tokens if res else None,
                           "completion_tokens": res.completion_tokens if res else None},
                payload={"error": err, "response": (res.content[:20000] if res else None),
                         "tool_calls": res.tool_calls if res else []},
            )
        except Exception:  # noqa: BLE001
            log.exception("Konnte Modellaufruf nicht protokollieren")
