"""Provider-agnostic chat client with failover, hedging, rate awareness and logging."""

import asyncio
import json
import re
import time
from collections import defaultdict, deque

import httpx

from . import config, metrics, minutes, store


class LLMError(RuntimeError):
    """Raised when no provider returns a usable answer."""


TRANSIENT = {408, 500, 502, 503, 504}
CALLER_RESERVE = 4
_recent: dict[str, deque] = defaultdict(deque)
_paused: dict[str, float] = {}
_why: dict[str, str] = {}  # slot: the error that paused it
_clients: dict[int, httpx.AsyncClient] = {}
_speed: dict[str, tuple[float, float]] = {}  # slot: (typical seconds, when measured)
_reached = -1e9  # When the internet last answered
MEMORY = 120  # Seconds before a slow model gets another chance


def _used_last_minute(name: str) -> int:
    window, now = _recent[name], time.monotonic()
    while window and now - window[0] > 60:
        window.popleft()
    return len(window)


def _slots(name: str) -> list[dict]:
    """A provider's main model, then its optional backup model with a separate quota."""
    provider = config.PROVIDERS[name]
    slots = [{**provider, "slot": name}]
    if provider.get("backup_model"):
        slots.append({**provider, "slot": f"{name}/backup", "model": provider["backup_model"]})
    return slots


def _candidates(preferred: str | None, background: bool, reserve: int = CALLER_RESERVE) -> list[dict]:
    """Order models for this request, skipping paused or nearly exhausted ones."""
    chain = list(config.LLM_CHAIN)
    if preferred in chain:
        chain.remove(preferred)
        chain.insert(0, preferred)
    if background:
        # Keep part of the per-minute quota free for the caller's own voice.
        chain = [n for n in chain if not config.PROVIDERS[n].get("rpm")
                 or _used_last_minute(n) < config.PROVIDERS[n]["rpm"] - reserve]
    now = time.monotonic()
    # Every provider's main model comes first, because a slow provider is often slow on all its models.
    slots = sorted((slot for name in chain for slot in _slots(name)), key=lambda s: s["slot"].endswith("/backup"))
    return [s for s in slots if _paused.get(s["slot"], 0) <= now] or slots


def _record(slot: str, seconds: float) -> None:
    typical, measured = _speed.get(slot, (seconds, 0))
    if time.monotonic() - measured > MEMORY:
        typical = seconds
    _speed[slot] = (typical * 0.5 + seconds * 0.5, time.monotonic())


def _by_speed(queue: list[dict]) -> list[dict]:
    """Keep the configured order, unless the first model has been clearly slower lately."""
    now = time.monotonic()

    def typical(provider: dict) -> float:
        seconds, measured = _speed.get(provider["slot"], (0.8, now))
        return seconds if now - measured <= MEMORY else 0.8

    if len(queue) > 1 and typical(queue[0]) > typical(queue[1]) + 0.5:
        return [queue[1], queue[0], *queue[2:]]
    return queue


def available() -> bool:
    """False when every model is paused, for example after running out of credit."""
    now = time.monotonic()
    if minutes.over_budget():
        return False
    return any(_paused.get(s["slot"], 0) <= now for name in config.LLM_CHAIN for s in _slots(name))


def why_paused() -> list[str]:
    if minutes.over_budget():
        return ["http 402 budget"]
    now = time.monotonic()
    return [_why[s["slot"]] for name in config.LLM_CHAIN for s in _slots(name) if _paused.get(s["slot"], 0) > now]


def back_in() -> int:
    """Seconds until the first paused model may be asked again."""
    now = time.monotonic()
    waits = [_paused.get(s["slot"], 0) - now for name in config.LLM_CHAIN for s in _slots(name)]
    return max(0, round(min(waits, default=0)))


async def online(fresh: bool = False) -> bool:
    """Whether any model provider can be reached at all. Sends no tokens, and any answer counts."""
    global _reached
    if config.DEMO_MODE or not fresh and time.monotonic() - _reached < 15:
        return True

    async def reach(url: str) -> bool:
        try:
            await _client().head(url, timeout=4)
        except httpx.ConnectError as exc:
            return bool(re.search(r"SSL|certificate", str(exc), re.IGNORECASE))
        except httpx.ConnectTimeout:
            return False
        except httpx.HTTPError:
            pass
        return True

    probes = [asyncio.create_task(reach(config.PROVIDERS[name]["url"])) for name in config.LLM_CHAIN]
    try:
        for probe in asyncio.as_completed(probes):
            if await probe:
                _reached = time.monotonic()
                return True
        return False
    finally:
        for probe in probes:
            probe.cancel()


def _pause(response: httpx.Response) -> tuple[float, str]:
    """How long to leave a model alone after it refused, and why."""
    status = response.status_code
    if status != 429:
        return 300, f"http {status}"  # A bad key, an empty balance or a missing model does not fix itself
    if re.search(r"spend_limit|credit_balance|insufficient_quota", response.text):
        return 300, "http 402"  # OpenAI answers 429 for an empty balance and for a hard spend limit too
    if re.search(r"per[ _-]?day|daily|\b[TR]PD\b", response.text, re.IGNORECASE):
        return 1800, "http 429 daily"
    try:
        return min(300, max(5, float(response.headers["retry-after"]))), "http 429"
    except (KeyError, ValueError):
        return 30, "http 429"


def _payload(provider: dict, messages: list[dict], max_tokens: int, temperature: float,
             tools: list[dict] | None = None) -> dict:
    payload = {
        "model": provider["model"],
        "messages": messages,
        # Some models spend hidden reasoning tokens from the same budget.
        provider.get("tokens_field", "max_tokens"): max_tokens + provider.get("token_headroom", 0),
        **provider.get("extra", {}),
    }
    if tools:
        payload["tools"] = tools
    if provider.get("send_temperature", True):
        payload["temperature"] = temperature
    return payload


def _client() -> httpx.AsyncClient:
    """One client per event loop, so replies reuse the open connection."""
    key = id(asyncio.get_running_loop())
    if key not in _clients or _clients[key].is_closed:
        _clients[key] = httpx.AsyncClient(limits=httpx.Limits(keepalive_expiry=60))
    return _clients[key]


async def _post(provider: dict, payload: dict) -> dict:
    headers = {"Authorization": f"Bearer {provider['key']}"}
    response = await _client().post(provider["url"], json=payload, headers=headers, timeout=config.LLM_TIMEOUT)
    response.raise_for_status()
    return response.json()


async def _ask(state: dict, agent: str, provider: dict, payload: dict) -> str | dict:
    """One request to one model. Logs the result and pauses models that refuse."""
    slot, started = provider["slot"], time.perf_counter()
    _recent[slot].append(time.monotonic())
    try:
        data = await _post(provider, payload)
        message = data["choices"][0]["message"]
        text = (message.get("content") or "").strip()
        if text or "tools" in payload:
            if agent == "caller":
                _record(slot, time.perf_counter() - started)
            store.log(state["id"], agent, "llm", int((time.perf_counter() - started) * 1000),
                      {"provider": provider["label"], "model": provider["model"], "usage": data.get("usage") or {}})
            metrics.spent(agent, provider["model"], data.get("usage") or {}, provider.get("prices", {}).get(provider["model"]))
            return message if "tools" in payload else text
        error = "empty response"
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        error = f"http {status}"
        if status not in TRANSIENT:
            seconds, error = _pause(exc.response)
            until = time.monotonic() + seconds
            _paused[slot], _why[slot] = until, error
            if status in {401, 402, 403}:
                _paused[f"{provider['name']}/backup"], _why[f"{provider['name']}/backup"] = until, error
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        error = type(exc).__name__
    store.log(state["id"], agent, "error", int((time.perf_counter() - started) * 1000),
              {"provider": provider["label"], "model": provider["model"], "error": error})
    raise LLMError(error)


async def chat(state: dict, agent: str, messages: list[dict], max_tokens: int = 200,
               temperature: float | None = None, background: bool = False,
               limit: float | None = None, tools: list[dict] | None = None) -> str | dict:
    """Return the first usable reply, or the whole message when tools are offered.

    With a limit, give up after that many seconds in total.
    """
    try:
        return await asyncio.wait_for(_race(state, agent, messages, max_tokens, temperature, background, tools), limit)
    except TimeoutError as exc:
        store.log(state["id"], agent, "error", int(limit * 1000), {"provider": agent, "error": "late"})
        raise LLMError("late") from exc


async def _race(state: dict, agent: str, messages: list[dict], max_tokens: int,
                temperature: float | None, background: bool, tools: list[dict] | None = None) -> str | dict:
    """Ask models in order. A slow caller reply races the next model; other work waits its turn."""
    if minutes.over_budget():
        raise LLMError("http 402 budget")
    temperature = config.TEMPERATURE if temperature is None else temperature
    # In a live call the caller does not use these models, so nothing is kept for him.
    queue = _candidates(state.get("provider"), background, 0 if state.get("live") else CALLER_RESERVE)
    if not queue:
        raise LLMError("quota reserved for caller")
    if len(queue) == 1:
        queue = queue * 2
    elif agent == "caller" and not state.get("provider"):
        queue = _by_speed(queue)
    patience = config.HEDGE_AFTER if agent == "caller" else None
    running: set[asyncio.Task] = set()
    models: dict[asyncio.Task, str] = {}
    began = time.perf_counter()
    error = "no provider"
    try:
        while queue or running:
            while queue and _paused.get(queue[0]["slot"], 0) > time.monotonic() and (running or len(queue) > 1):
                queue.pop(0)
            if queue:
                provider = queue.pop(0)
                payload = _payload(provider, messages, max_tokens, temperature, tools)
                task = asyncio.create_task(_ask(state, agent, provider, payload))
                models[task] = provider["model"]
                running.add(task)
            if not running:
                break
            done, running = await asyncio.wait(running, timeout=patience if queue else None,
                                               return_when=asyncio.FIRST_COMPLETED)
            if not done and queue:
                # Losing the race counts as slow, even though the request is about to be cancelled.
                _record(provider["slot"], patience + 1.5)
            for task in done:
                if task.exception() is None:
                    return task.result()
                if not isinstance(task.exception(), LLMError):
                    raise task.exception()
                error = str(task.exception())
    finally:
        for task in running:
            task.cancel()
            if agent == "caller":
                # The slower model of a race. Without this row the log could not explain a long wait.
                store.log(state["id"], agent, "outrun", int((time.perf_counter() - began) * 1000), {"model": models.get(task, "")})
    raise LLMError(error)


def parse_json(text: str) -> dict:
    """Extract the first JSON object from a model reply."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise LLMError("no json")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise LLMError("bad json") from exc
    if not isinstance(data, dict):
        raise LLMError("json is not an object")
    return data
