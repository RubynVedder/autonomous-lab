import asyncio

import pytest
from sqlalchemy import select

from autonomous_lab.models import ModelCallStat
from autonomous_lab.ollama import OllamaError, OllamaUnavailable
from autonomous_lab.scheduler import ModelRejected, ModelScheduler, SchedulerHalted

MSG = [{"role": "user", "content": "hi"}]


@pytest.fixture
async def sched(ollama_client, events, sm):
    s = ModelScheduler(ollama_client, events, sm, concurrency=1, max_model_bytes=23_000_000_000)
    s.start()
    yield s
    await s.stop()


async def test_simple_call_and_stats(sched, sm, events):
    r = await sched.submit("small:latest", MSG, agent_id=None)
    assert r.content == "echo:hi" and r.prompt_tokens == 7 and r.completion_tokens == 3
    with sm() as s:
        st = s.execute(select(ModelCallStat)).scalar_one()
    assert st.ok and st.model == "small:latest"
    ev = events.list(type="MODEL_CALL")[0]
    assert ev.payload["response"] == "echo:hi" and len(ev.parameters["prompt_sha256"]) == 64


async def test_name_without_tag_resolves_latest(sched):
    assert (await sched.submit("small", MSG)).content == "echo:hi"


async def test_unknown_model_rejected(sched):
    with pytest.raises(ModelRejected, match="nicht vorhanden"):
        await sched.submit("nope:1b", MSG)


async def test_oversized_model_rejected(sched):
    with pytest.raises(ModelRejected, match="GPU-Budget"):
        await sched.submit("big:latest", MSG)


async def test_never_parallel_on_gpu(sched, fake_ollama):
    fake_ollama.delay = 0.05
    await asyncio.gather(*[sched.submit("small:latest", [{"role": "user", "content": str(i)}])
                           for i in range(6)])
    assert fake_ollama.max_active == 1 and len(fake_ollama.calls) == 6


async def test_priority_order(sched, fake_ollama):
    fake_ollama.delay = 0.05
    first = asyncio.create_task(sched.submit("small:latest", [{"role": "user", "content": "blocker"}]))
    await asyncio.sleep(0.01)  # blocker läuft, Rest wartet in der Queue
    tasks = [asyncio.create_task(sched.submit("small:latest", [{"role": "user", "content": f"p{p}"}],
                                              priority=p)) for p in (7, 2, 9, 0)]
    await asyncio.gather(first, *tasks)
    order = [c["messages"][-1]["content"] for c in fake_ollama.calls]
    assert order == ["blocker", "p0", "p2", "p7", "p9"]


async def test_halt_rejects_and_cancels(sched, fake_ollama, events):
    fake_ollama.delay = 0.2
    running = asyncio.create_task(sched.submit("small:latest", MSG))
    queued = asyncio.create_task(sched.submit("small:latest", MSG))
    await asyncio.sleep(0.05)
    cancelled = sched.halt("test")
    assert cancelled == 2
    for t in (running, queued):
        with pytest.raises(SchedulerHalted):
            await t
    with pytest.raises(SchedulerHalted):
        await sched.submit("small:latest", MSG)
    assert any(e.action == "scheduler.halted" for e in events.list(type="SECURITY_EVENT"))
    sched.resume()
    assert (await sched.submit("small:latest", MSG)).content == "echo:hi"


# ---------------- Chaos ----------------
async def test_ollama_down_then_recovers(sched, fake_ollama, sm):
    await sched.submit("small:latest", MSG)  # Modellliste im Cache
    fake_ollama.down = True
    with pytest.raises(OllamaError):
        await sched.submit("small:latest", MSG)
    fake_ollama.down = False
    assert (await sched.submit("small:latest", MSG)).content == "echo:hi"
    with sm() as s:
        oks = [r.ok for r in s.execute(select(ModelCallStat).order_by(ModelCallStat.id)).scalars()]
    assert oks == [True, False, True]


async def test_ollama_down_at_model_check(ollama_client, events, sm, fake_ollama):
    s = ModelScheduler(ollama_client, events, sm)
    fake_ollama.down = True
    with pytest.raises(OllamaUnavailable):
        await s.submit("small:latest", MSG)


async def test_model_error_does_not_kill_worker(sched, fake_ollama):
    fake_ollama.fail_chat = True
    with pytest.raises(OllamaError, match="500"):
        await sched.submit("small:latest", MSG)
    fake_ollama.fail_chat = False
    assert (await sched.submit("small:latest", MSG)).content == "echo:hi"
    assert sched.status()["workers_alive"] == 1


async def test_crashed_worker_is_restarted(sched):
    for w in sched._workers:
        w.cancel()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert sched.status()["workers_alive"] == 0
    r = await sched.submit("small:latest", MSG)  # submit startet Worker neu
    assert r.content == "echo:hi" and sched.status()["workers_alive"] == 1


async def test_timeout(ollama_client, events, sm, fake_ollama):
    s = ModelScheduler(ollama_client, events, sm, default_timeout=0.05)
    s.start()
    fake_ollama.delay = 0.5
    with pytest.raises(OllamaError, match="Zeitlimit"):
        await s.submit("small:latest", MSG)
    fake_ollama.delay = 0
    assert (await s.submit("small:latest", MSG)).content == "echo:hi"  # Worker lebt weiter
    await s.stop()
