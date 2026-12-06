"""Schlanker Ollama-Client. Nur die Control Plane spricht mit Ollama – nie ein Agentencontainer."""
from dataclasses import dataclass, field

import httpx


class OllamaError(Exception):
    pass


class OllamaUnavailable(OllamaError):
    pass


@dataclass
class ModelInfo:
    name: str
    size_bytes: int
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None


@dataclass
class ChatResult:
    model: str
    content: str
    thinking: str | None
    tool_calls: list = field(default_factory=list)
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_duration_ms: float | None = None
    load_duration_ms: float | None = None


class OllamaClient:
    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self._transport = transport

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=self._transport)

    async def _get(self, path: str, timeout: float = 5.0) -> dict:
        try:
            async with self._client(timeout) as c:
                r = await c.get(path)
                r.raise_for_status()
                return r.json()
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as e:
            raise OllamaUnavailable(f"Ollama nicht erreichbar: {e}") from e
        except httpx.HTTPError as e:
            raise OllamaError(str(e)) from e

    async def version(self) -> str:
        return (await self._get("/api/version"))["version"]

    async def list_models(self) -> list[ModelInfo]:
        data = await self._get("/api/tags")
        out = []
        for m in data.get("models", []):
            d = m.get("details") or {}
            out.append(ModelInfo(m["name"], int(m.get("size", 0)), d.get("family"),
                                 d.get("parameter_size"), d.get("quantization_level")))
        return out

    async def loaded_models(self) -> list[dict]:
        return (await self._get("/api/ps")).get("models", [])

    async def chat(self, model: str, messages: list[dict], *, options: dict | None = None,
                   tools: list | None = None, fmt: str | dict | None = None,
                   think: bool | None = None, timeout: float = 300.0) -> ChatResult:
        body: dict = {"model": model, "messages": messages, "stream": False}
        if options:
            body["options"] = options
        if tools:
            body["tools"] = tools
        if fmt is not None:
            body["format"] = fmt
        if think is not None:
            body["think"] = think
        try:
            async with self._client(timeout) as c:
                r = await c.post("/api/chat", json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise OllamaUnavailable(f"Ollama nicht erreichbar: {e}") from e
        except httpx.TimeoutException as e:
            raise OllamaError(f"Zeitlimit {timeout}s überschritten") from e
        if r.status_code != 200:
            raise OllamaError(f"HTTP {r.status_code}: {r.text[:500]}")
        d = r.json()
        msg = d.get("message") or {}
        ns = 1e6
        return ChatResult(
            model=d.get("model", model),
            content=msg.get("content", ""),
            thinking=msg.get("thinking"),
            tool_calls=msg.get("tool_calls") or [],
            prompt_tokens=d.get("prompt_eval_count"),
            completion_tokens=d.get("eval_count"),
            total_duration_ms=(d["total_duration"] / ns) if d.get("total_duration") else None,
            load_duration_ms=(d["load_duration"] / ns) if d.get("load_duration") else None,
        )
