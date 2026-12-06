import asyncio
import json

import httpx
import pytest

from autonomous_lab.db import init_db, make_engine, make_sessionmaker
from autonomous_lab.events import EventStore
from autonomous_lab.ollama import OllamaClient


class FakeOllama:
    """Nachbau der Ollama-HTTP-API für Unit-Tests. Zählt parallele Aufrufe."""

    def __init__(self):
        self.models = {"small:latest": 4_000_000_000, "big:latest": 40_000_000_000}
        self.delay = 0.0
        self.down = False
        self.fail_chat = False
        self.active = 0
        self.max_active = 0
        self.calls: list[dict] = []

    async def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        p = request.url.path
        if p == "/api/version":
            return httpx.Response(200, json={"version": "fake-1.0"})
        if p == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": n, "size": s, "details": {"family": "fake"}} for n, s in self.models.items()]})
        if p == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if p == "/api/chat":
            body = json.loads(request.content)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                await asyncio.sleep(self.delay)
                self.calls.append(body)
                if self.fail_chat:
                    return httpx.Response(500, text="model crashed")
                last = body["messages"][-1]["content"]
                return httpx.Response(200, json={
                    "model": body["model"], "message": {"role": "assistant", "content": f"echo:{last}"},
                    "prompt_eval_count": 7, "eval_count": 3, "total_duration": 5_000_000})
            finally:
                self.active -= 1
        return httpx.Response(404)


@pytest.fixture
def fake_ollama():
    return FakeOllama()


@pytest.fixture
def ollama_client(fake_ollama):
    return OllamaClient("http://fake", transport=httpx.MockTransport(fake_ollama.handler))


@pytest.fixture
def sqlite_url(tmp_path):
    return f"sqlite:///{tmp_path / 'lab.db'}"


@pytest.fixture
def engine(sqlite_url):
    e = make_engine(sqlite_url)
    init_db(e)
    yield e
    e.dispose()


@pytest.fixture
def sm(engine):
    return make_sessionmaker(engine)


@pytest.fixture
def events(sm):
    return EventStore(sm)
