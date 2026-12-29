"""Single-process gateway for the exercise's self-hosted simulated providers."""

import asyncio
import json
import math
import os
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field


class Generation(BaseModel):
    capability: str
    message: str = Field(min_length=1)
    system: str | None = None
    stream: bool = False


class ProviderFailure(Exception):
    def __init__(self, transient: bool = True):
        self.transient = transient


def tokens(message):
    return math.ceil(len(message) / 4)


class Governance:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.spent = defaultdict(int)
        self.reserved = defaultdict(int)
        self.requests = defaultdict(deque)

    async def admit(self, policy):
        if "requests_per_window" not in policy:
            return
        key = policy["env"]
        now = time.monotonic()
        async with self.lock:
            window = self.requests[key]
            while window and window[0] <= now - policy["window_s"]:
                window.popleft()
            if len(window) >= policy["requests_per_window"]:
                raise HTTPException(
                    429, "rate_limit_exhausted",
                    headers={"Retry-After": str(max(1, math.ceil(window[0] + policy["window_s"] - now)))},
                )
            window.append(now)

    async def reserve(self, policy, amount):
        if "budget_nano_usd" not in policy:
            return
        key = policy["env"]
        async with self.lock:
            if self.spent[key] + self.reserved[key] + amount > policy["budget_nano_usd"]:
                raise HTTPException(429, "budget_exhausted")
            self.reserved[key] += amount

    async def settle(self, policy, reserved, charge):
        if "budget_nano_usd" not in policy:
            return
        key = policy["env"]
        async with self.lock:
            self.reserved[key] -= reserved
            self.spent[key] += charge


@asynccontextmanager
async def lifespan(app):
    cfg = json.loads(Path(os.getenv("GATEWAY_CONFIG", "/srv/config.json")).read_text(encoding="utf-8"))
    # Fail early when required service credentials are absent.
    for name in [p["key_env"] for p in cfg["providers"].values()] + [k["env"] for k in cfg["keys"][:1]]:
        if not os.environ.get(name):
            raise RuntimeError(f"Missing gateway setting: {name}")
    async with httpx.AsyncClient(trust_env=False) as client:
        app.state.cfg, app.state.client, app.state.gov = cfg, client, Governance()
        yield


app = FastAPI(lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok"}


def authenticate(cfg, authorization):
    if authorization and authorization.startswith("Bearer "):
        supplied = authorization[7:].encode("utf-8")
        for policy in cfg["keys"]:
            key = os.getenv(policy["env"])
            if key and secrets.compare_digest(key.encode("utf-8"), supplied):
                return policy
    raise HTTPException(401, "invalid_gateway_key", headers={"WWW-Authenticate": "Bearer"})


def request_params(cfg, route, cap, generation):
    provider = route["provider"]
    p = cfg["providers"][provider]
    secret = os.environ[p["key_env"]]
    payload = {
        "model": route["model"],
        "messages": [{"role": "user", "content": generation.message}],
        "max_tokens": cap["max_tokens"],
        "stream": generation.stream,
    }
    if provider == "openai":
        headers = {"Authorization": f"Bearer {secret}"}
        if generation.system:
            payload["messages"].insert(0, {"role": "system", "content": generation.system})
    else:
        headers = {"x-api-key": secret, "anthropic-version": "2023-06-01"}
        if generation.system:
            payload["system"] = generation.system
    return p["url"], {"json": payload, "headers": headers, "timeout": httpx.Timeout(cap["timeout_s"])}


def require_success(response):
    if response.status_code != 200:
        raise ProviderFailure(response.status_code in (408, 429) or response.status_code >= 500)


async def sync_text(client, url, kwargs, timeout_s):
    async with asyncio.timeout(timeout_s):
        response = await client.post(url, **kwargs)
        require_success(response)
        data = response.json()
        if "choices" in data:
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ProviderFailure(False)
            return choice["message"]["content"]
        if data.get("stop_reason") == "max_tokens":
            raise ProviderFailure(False)
        return "".join(block.get("text", "") for block in data["content"])


async def native_chunks(client, url, kwargs, timeout_s):
    # Bound the time to connect/read each SSE chunk. The protocol requires a
    # terminal marker; an early EOF is never a successful generation.
    async with client.stream("POST", url, **kwargs) as response:
        require_success(response)
        event = ""
        async for line in response.aiter_lines():
            if not line:
                event = ""
            elif line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                raw = line[5:].strip()
                if raw == "[DONE]":
                    return
                data = json.loads(raw)
                if event == "error" or data.get("type") == "error" or "error" in data:
                    raise ProviderFailure()
                if event == "message_stop" or data.get("type") == "message_stop":
                    return
                if data.get("type") == "content_block_delta":
                    part = data.get("delta", {}).get("text")
                elif data.get("type") == "message_delta":
                    if data.get("delta", {}).get("stop_reason") == "max_tokens":
                        raise ProviderFailure(False)
                    part = None
                else:
                    choices = data.get("choices") or []
                    if choices and choices[0].get("finish_reason") == "length":
                        raise ProviderFailure(False)
                    part = choices[0].get("delta", {}).get("content") if choices else None
                if part:
                    yield part
        raise ProviderFailure()


def event(kind, data):
    header = f"event: {kind}\n" if kind else ""
    return f"{header}data: {json.dumps(data, ensure_ascii=False)}\n\n"


def destinations(cap):
    for route in cap["routes"]:
        for retry in range(route["attempts"]):
            yield route, cap["backoff_s"] * 2 ** (retry - 1) if retry else 0


def pricing(cfg, gen, cap, route):
    inp, out = cfg["prices_nano_usd_per_token"][route["model"]]
    input_cost = (tokens(gen.message) + tokens(gen.system or "")) * inp
    return input_cost, out, input_cost + cap["max_tokens"] * out


def failure_status(exc):
    return HTTPException(503, "generation_unavailable") if exc.transient else HTTPException(502, "provider_rejected_request")


@app.post("/generate")
async def generate(body: Generation, request: Request, authorization: str | None = Header(default=None)):
    cfg, client, gov = request.app.state.cfg, request.app.state.client, request.app.state.gov
    policy = authenticate(cfg, authorization)
    cap = cfg["capabilities"].get(body.capability)
    if cap is None:
        raise HTTPException(404, "unknown_capability")
    await gov.admit(policy)
    if not body.stream:
        for route, delay in destinations(cap):
            if delay:
                await asyncio.sleep(delay)
            in_cost, out, reserved = pricing(cfg, body, cap, route)
            await gov.reserve(policy, reserved)
            actual = 0
            try:
                url, kwargs = request_params(cfg, route, cap, body)
                value = await sync_text(client, url, kwargs, cap["timeout_s"])
                actual = in_cost + tokens(value) * out
                return {"text": value}
            except ProviderFailure as exc:
                if not exc.transient:
                    raise failure_status(exc) from exc
            except (httpx.TransportError, TimeoutError, KeyError, IndexError, ValueError, TypeError):
                pass
            finally:
                await gov.settle(policy, reserved, actual)
        raise HTTPException(503, "generation_unavailable")

    # Perform admission and select a provider before committing HTTP status.
    # Once a text chunk is exposed, only an SSE error may terminate the stream.
    for route, delay in destinations(cap):
        if delay:
            await asyncio.sleep(delay)
        in_cost, out, reserved = pricing(cfg, body, cap, route)
        await gov.reserve(policy, reserved)
        url, kwargs = request_params(cfg, route, cap, body)
        chunks = native_chunks(client, url, kwargs, cap["timeout_s"])
        try:
            first_chunk = await anext(chunks)
        except (ProviderFailure, httpx.TransportError, TimeoutError, ValueError, TypeError, StopAsyncIteration) as exc:
            await chunks.aclose()
            await gov.settle(policy, reserved, 0)
            if isinstance(exc, ProviderFailure) and not exc.transient:
                raise failure_status(exc) from exc
            continue
        except BaseException:
            await chunks.aclose()
            await gov.settle(policy, reserved, 0)
            raise

        async def stream():
            length = len(first_chunk)
            try:
                yield event(None, {"chunk": first_chunk})
                async for chunk in chunks:
                    length += len(chunk)
                    yield event(None, {"chunk": chunk})
                yield event("end", {})
            except (ProviderFailure, httpx.TransportError, TimeoutError, ValueError, TypeError):
                yield event("error", {"message": "A geração foi interrompida"})
            finally:
                await chunks.aclose()
                await gov.settle(policy, reserved, in_cost + math.ceil(length / 4) * out)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})
    raise HTTPException(503, "generation_unavailable")
