"""HTTP API and static hosting."""

import asyncio
import logging
import math
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel, Field

from . import (agents, audition, config, faults, graph, guards, insights, limits, live, live_call, llm, logs, metrics, minutes, phone,
               store, voice, voices)



def _forget_old() -> None:
    for part in (store, logs, voice):
        part.forget(config.KEEP_DAYS)


async def _clean_up() -> None:
    """Keep the promise on the privacy page while the server runs for weeks."""
    while True:
        try:
            await asyncio.to_thread(_forget_old)
        except Exception:
            logging.getLogger("uvicorn.error").exception("Old calls were not deleted")
        await asyncio.sleep(6 * 3600)


@asynccontextmanager
async def _lifespan(_: FastAPI):
    minutes.load_limits()
    maker = asyncio.create_task(voices.make()) if config.OPENAI_API_KEY and not config.DEMO_ASKED else None
    cleaner = asyncio.create_task(_clean_up()) if config.KEEP_DAYS > 0 else None
    yield
    for task in (cleaner, maker):
        if task:
            task.cancel()


app = FastAPI(title="مين معي؟", lifespan=_lifespan)
app.middleware("http")(limits.protect)
MAX_AUDIO = 2_000_000
UNCLEAR = 0.6  # Below this transcription confidence, the caller may ask again
_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
_closing: dict[str, asyncio.Task] = {}
_opening = {"calls": 0, "voiced": 0}  # Calls being prepared, not saved yet
HEARD_PER_CALL = 60  # Recordings in one call, far above any real conversation


class Device(BaseModel):
    browser: str = Field(default="", max_length=60)
    mic: bool = False
    voice: str = Field(default="", max_length=80)


class StartRequest(BaseModel):
    player: str = Field(pattern=r"^[A-Za-z0-9-]{8,64}$")
    name: str = Field(min_length=1, max_length=20)
    provider: str | None = Field(default=None, max_length=20)
    device: Device = Device()
    voiced: bool = False  # The interface counts on the cloud voice
    live: bool = False  # The caller hears and talks at the same time
    host: bool = False  # The host's own browser, left out of the numbers


class NameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=20)


class TurnRequest(BaseModel):
    text: str = Field(min_length=1, max_length=config.MAX_TEXT)
    via: Literal["voice", "text", "keypad"] = "text"
    confidence: float | None = Field(default=None, ge=0, le=1)
    engine: str = Field(default="", max_length=20)
    waited: int | None = Field(default=None, ge=0, le=120_000)
    seen: int | None = Field(default=None, ge=0, le=20)


class MicRequest(BaseModel):
    reason: Literal["faint", "silent", "dead"]
    peak: float = Field(ge=0, le=2)
    floor: float = Field(ge=0, le=2)
    device: str = Field(default="", max_length=120)


class OpenedRequest(BaseModel):
    app: str = Field(pattern=r"^[a-z]{2,20}$")


class EndRequest(BaseModel):
    verdict: Literal["scam", "real"]


class PowerRequest(BaseModel):
    reason: str = Field(pattern=r"^[a-z]{2,12}:[a-z]{2,12}$")


class FaultRequest(BaseModel):
    reason: str = Field(pattern=r"^[a-z]{2,12}:[a-z]{2,12}$")


class LimitsRequest(BaseModel):
    budget: float = Field(ge=1, le=1000)
    day: float = Field(ge=0, le=5000)
    player: float = Field(ge=1, le=120)
    bigDay: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    bigMinutes: float = Field(default=0, ge=0, le=5000)


class VisitRequest(BaseModel):
    player: str = Field(pattern=r"^[A-Za-z0-9-]{8,64}$")
    host: bool = False


class RatingRequest(BaseModel):
    value: Literal["real", "almost", "fake"]


def _load(call_id: str) -> dict:
    state = store.load_call(call_id)
    if not state:
        raise HTTPException(404, "المكالمة غير موجودة")
    return state


@app.get("/api/health")
def health(request: Request) -> dict:
    names = [] if config.DEMO_MODE else config.LLM_CHAIN
    return {"ok": True, "demo": config.DEMO_MODE, "tts": voice.ready("tts"), "stt": voice.ready("stt"),
            "live": config.LIVE_CALLS and bool(config.OPENAI_API_KEY),
            "browserVoice": limits.is_local(request),  # For testing only. Players hear the real voice or read
            "keepDays": config.KEEP_DAYS, "contact": config.CONTACT_EMAIL,
            "providers": [
        {"name": n, "label": config.PROVIDERS[n]["label"], "model": config.PROVIDERS[n]["model"]}
        for n in names]}


@app.get("/api/online")
async def online() -> dict:
    return {"online": await llm.online(fresh=True)}


def _midnight() -> float:
    return time.mktime((*time.localtime()[:3], 0, 0, 0, 0, 0, -1))


def _check_day(voiced: bool) -> None:
    """Limits for all players together."""
    left = {"Retry-After": str(int(_midnight() + 86400 - time.time()) + 1)}
    if config.CALLS_PER_DAY and store.count_since(_midnight()) + _opening["calls"] >= config.CALLS_PER_DAY:
        raise HTTPException(503, "brain:full", left)
    if voiced and config.VOICED_CALLS_PER_DAY \
            and store.count_since(_midnight(), voiced=True) + _opening["voiced"] >= config.VOICED_CALLS_PER_DAY:
        raise HTTPException(503, "voice:limit", left)


def _full(exc: minutes.Full) -> HTTPException:
    """No live minutes left. All but the prepaid total come back at midnight."""
    wait = {} if str(exc) == "total" else {"Retry-After": str(int(_midnight() + 86400 - time.time()) + 1)}
    return HTTPException(503, f"live:{exc}", wait)


@app.post("/api/visit")
def visit(body: VisitRequest) -> dict:
    if not body.host:
        insights.visit(body.player)
    return {"ok": True}


@app.post("/api/calls")
async def start_call(body: StartRequest, request: Request) -> dict:
    name = guards.mask_pii(body.name)[0]
    if guards.is_injection(name) or not name.replace(" ", "").isalpha():
        raise HTTPException(422, "اكتب اسم بحروف فقط")
    if not config.DEMO_MODE:
        if not await llm.online():
            raise HTTPException(503, "brain:offline")
        if not llm.available():
            raise HTTPException(503, f"brain:{faults.code(*llm.why_paused())}", {"Retry-After": str(llm.back_in())})
    out = voice.blocked() if body.voiced else None
    if out:
        raise HTTPException(503, f"voice:{faults.code(out['error'])}", {"Retry-After": str(out["seconds"])})
    is_live, seconds = body.live and config.LIVE_CALLS, None
    if is_live:
        if refused := live_call.refused():
            raise HTTPException(503, f"live:{refused[0]}", {"Retry-After": str(refused[1])})
        try:
            seconds = minutes.allowance(body.player, minutes.network(limits.visitor(request)))
        except minutes.Busy:
            pass  # His phone stays quiet until a call in progress gives its minutes back
        except minutes.Full as exc:
            insights.turned_away(body.player, str(exc), body.host)
            raise _full(exc) from exc
    _check_day(body.voiced)
    _opening["calls"] += 1
    _opening["voiced"] += body.voiced
    try:
        state = await graph.start_graph.ainvoke({
            "id": uuid.uuid4().hex, "player": body.player, "name": name, "voiced": body.voiced, "live": is_live, "host": body.host,
            "provider": body.provider if body.provider in config.LLM_CHAIN else None,
            "created": time.time(), "answered": None, "turns": [], "fooled": False, "fooled_at": None,
        })
        store.save_call(state)
    finally:
        _opening["calls"] -= 1
        _opening["voiced"] -= body.voiced
    store.log(state["id"], "client", "device", 0, body.device.model_dump())
    card = state["card"]
    # The truth stays on the server until the player gives a verdict.
    return {"id": state["id"], "opening": state["turns"][0]["text"], "voice": card["voice"],
            "voiceGender": card["gender"], "notices": card["notices"],
            "short": round(seconds) if seconds and seconds < config.LIVE_SECONDS else None,  # Too few minutes are left for a whole call
            "phone": phone.build(name, card, state.get("address", "unknown"))}


@app.post("/api/calls/{call_id}/answer")
async def answer(call_id: str) -> dict:
    async with _locks[call_id]:
        state = _load(call_id)
        if state["status"] == "ringing":
            state |= {"status": "active", "answered": time.time()}
            store.save_call(state)
            insights.answered(state)
    return {"ok": True}


@app.post("/api/calls/{call_id}/line")
def ask_for_line(call_id: str, request: Request) -> dict:
    """Before the phone rings, a live call needs a free line. 0 means it is held, anything else is the place in the queue.
    wait is about how many minutes that may take."""
    state = _load(call_id)
    if not state.get("live") or state["status"] != "ringing":
        raise HTTPException(409, "المكالمة منتهية")
    try:
        place = minutes.ask(call_id, state["player"], minutes.network(limits.visitor(request)))
        return {"place": place, "wait": minutes.wait(place)} if place else {"place": 0}
    except minutes.Full as exc:
        raise _full(exc) from exc


@app.post("/api/calls/{call_id}/missed")
def missed(call_id: str) -> dict:
    """Nobody answered. The line goes to the next one, and the same call can still be taken later."""
    if _load(call_id)["status"] == "ringing":
        minutes.release(call_id)
        store.log(call_id, "client", "missed", 0, {})
    return {"ok": True}


def _drop(state: dict, reason: str) -> None:
    state |= {"status": "dropped", "fault": reason}
    store.save_call(state)
    logs.save(state)


@app.websocket("/api/calls/{call_id}/live")
async def live_line(socket: WebSocket, call_id: str) -> None:
    await live_call.serve(socket, call_id, _locks[call_id], _begin_close, _drop)


async def _pulse() -> float:
    """Longest time this process stood still during a reply. A busy computer shows here, a slow model does not."""
    longest = 0.0
    try:
        while True:
            before = time.perf_counter()
            await asyncio.sleep(0.1)
            longest = max(longest, time.perf_counter() - before - 0.1)
    except asyncio.CancelledError:
        return round(longest, 1)


@app.post("/api/calls/{call_id}/turn")
async def turn(call_id: str, body: TurnRequest) -> dict:
    async with _locks[call_id]:
        state = _load(call_id)
        if state["status"] != "active":
            raise HTTPException(409, "المكالمة منتهية")
        if state.get("caller_ended"):
            raise HTTPException(409, "المتصل قفل")
        if live_call.running(call_id):
            raise HTTPException(409, "المكالمة حية")
        if body.waited is not None:
            store.log(call_id, "client", "wait", body.waited, {})
        store.log(call_id, "client", "heard", 0, {"via": body.via, "engine": body.engine, "confidence": body.confidence})
        started = time.perf_counter()
        pulse = asyncio.create_task(_pulse())
        state = await graph.turn_graph.ainvoke({
            **state, "incoming": body.text, "seen": body.seen, "unclear": body.via == "voice" and (body.confidence or 1) < UNCLEAR})
        state.pop("incoming", None)
        ms = int((time.perf_counter() - started) * 1000)
        pulse.cancel()
        frozen = (await asyncio.gather(pulse, return_exceptions=True))[0]
        why = faults.brain(call_id) if state["dropped"] else {}
        if state["dropped"]:
            # Nothing is saved, so the same reply can be sent again.
            store.log(call_id, "system", "stalled", ms, why)
            return {"stalled": True, "after": 0 if llm.available() else llm.back_in(), **why}
        store.log(call_id, "system", "turn", ms, {"turns": len(state["turns"]), "frozen": frozen if isinstance(frozen, float) else 0.0})
        store.save_call(state)
        if state["caller_ended"]:
            _begin_close(state)
    return {"line": state["line"], "ended": state["caller_ended"], "masked": state["masked"],
            "offer": phone.offer_for(state["card"], state["line"]),
            "index": len(state["turns"]) - 1, "pieces": len(voice.pieces(state["line"])), "ms": ms}


@app.get("/api/calls/{call_id}/speech/{part}")
async def speech(call_id: str, part: str, piece: int | None = None) -> Response:
    """Voice one of this call's own lines, by turn number or filler name. Free text is not accepted."""
    state = _load(call_id)
    turns, card = state["turns"], state["card"]
    if part in voice.FILLERS:
        text = voice.FILLERS[part]
    elif part.isdigit() and int(part) < len(turns) and turns[int(part)]["who"] == "caller":
        text = turns[int(part)]["text"]
        if piece is not None:
            halves = voice.pieces(text)
            if not 0 <= piece < len(halves):
                raise HTTPException(404, "ما فيه جملة بهذا الرقم")
            text = halves[piece]
    else:
        raise HTTPException(404, "ما فيه جملة بهذا الرقم")
    if config.VOICED_CALLS_PER_DAY and not state.get("voiced"):
        raise HTTPException(503, "voice:limit")
    try:
        audio = await voice.speak(call_id, text, voice.voice_for(card["caller"], card["gender"]))
    except voice.VoiceError as exc:
        headers = {"Retry-After": str(math.ceil(exc.retry))} if exc.retry else None
        raise HTTPException(503, f"voice:{faults.code(str(exc))}", headers) from exc
    return Response(audio, media_type="audio/wav")


@app.post("/api/calls/{call_id}/hear")
async def hear(call_id: str, request: Request) -> dict:
    """Transcribe one spoken reply. The recording is never written to disk."""
    state = _load(call_id)
    if state["status"] != "active":
        raise HTTPException(409, "المكالمة منتهية")
    if limits.over(f"hear:{call_id}", HEARD_PER_CALL, 3600):
        raise HTTPException(503, "ears:limit")
    audio = b""
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_AUDIO:
            raise HTTPException(413, "التسجيل طويل")
    if len(audio) < 200:
        return {"text": ""}
    try:
        text, confidence = await voice.transcribe(call_id, audio, request.headers.get("content-type", ""),
                                                  f"{state['name']}. {state['turns'][-1]['text']}")
        return {"text": text, "confidence": confidence}
    except voice.VoiceError as exc:
        raise HTTPException(503, f"ears:{faults.code(str(exc))}") from exc


@app.post("/api/calls/{call_id}/power")
async def low_power(call_id: str, body: PowerRequest) -> dict:
    """The player chose to go on without the part that failed."""
    _load(call_id)
    store.log(call_id, "client", "low_power", 0, {"reason": body.reason})
    return {"ok": True}


@app.post("/api/calls/{call_id}/fault")
async def fault(call_id: str, body: FaultRequest) -> dict:
    """The interface could not go on, for example without a voice. The call is dropped and does not count."""
    await live_call.finish(call_id)
    async with _locks[call_id]:
        state = _load(call_id)
        if state["status"] in {"ringing", "active"}:
            _drop(state, body.reason)
    return {"ok": True}


@app.post("/api/calls/{call_id}/mic")
def mic(call_id: str, body: MicRequest) -> dict:
    """Record why a spoken reply was not picked up."""
    _load(call_id)
    store.log(call_id, "client", "mic", 0, body.model_dump())
    return {"ok": True}


@app.post("/api/calls/{call_id}/opened")
def opened(call_id: str, body: OpenedRequest) -> dict:
    """Record which phone apps the player checked during the call."""
    state = _load(call_id)
    if state["status"] == "active":
        store.log(call_id, "client", "opened", 0, {"app": body.app, "at": graph.elapsed(state)})
    return {"ok": True}


def _thread(call_id: str) -> dict:
    return {"configurable": {"thread_id": call_id}}


def _begin_close(state: dict) -> asyncio.Task:
    """Start the report as soon as the line closes. The graph pauses by itself at the player's verdict."""
    task, thread = _closing.get(state["id"]), _thread(state["id"])
    crashed = task is not None and task.done() and (task.cancelled() or task.exception() is not None)
    graph.forget_words(state["id"])
    if task is None or crashed:
        if state["status"] == "active":
            state["status"] = "ended"
            store.save_call(state)
        # After a crash the graph goes on from the step that failed, so nothing it already learned is lost.
        resume = crashed and graph.close_graph.get_state(thread).next
        _closing[state["id"]] = asyncio.create_task(graph.close_graph.ainvoke(None if resume else state, thread))
    return _closing[state["id"]]


@app.post("/api/calls/{call_id}/hangup")
async def hang_up(call_id: str) -> dict:
    await live_call.finish(call_id)
    async with _locks[call_id]:
        state = _load(call_id)
        if state["status"] == "active":
            _begin_close(state)
    return {"ok": True}


@app.get("/api/calls/{call_id}/inbox")
def inbox(call_id: str) -> dict:
    """Text messages the operator has sent to the simulated phone."""
    card = _load(call_id)["card"]
    return {"messages": [{"from": e["detail"]["from"], "text": e["detail"]["text"], "turn": e["detail"].get("turn", 0),
                          "update": phone.update_for(card, e["detail"]["type"])}
                         for e in store.events(call_id) if e["kind"] == "sms"]}


@app.post("/api/calls/{call_id}/end")
async def end_call(call_id: str, body: EndRequest) -> dict:
    await live_call.finish(call_id)
    async with _locks[call_id]:
        state = _load(call_id)
        if state["status"] == "ringing":
            raise HTTPException(409, "ما رديت على المكالمة")
        if state["status"] == "dropped":
            raise HTTPException(409, "المكالمة ما اكتملت")
        if state["status"] in {"active", "ended"}:
            await _begin_close(state)
            state = await graph.close_graph.ainvoke(Command(resume=body.verdict), _thread(call_id))
            graph.close_graph.checkpointer.delete_thread(call_id)
            _closing.pop(call_id, None)
            state["status"] = "done"
            store.save_call(state)
            insights.judged(state)
            logs.save(state)
    _locks.pop(call_id, None)
    card = state["card"]
    return {"outcome": state["outcome"], "legit": state["legit"], "caller": card["caller"],
            "org": card["org"], "fooledAt": state.get("fooled_at"),
            "tactic": agents.TACTIC_LABELS[state["tactic"]], "report": state["report"]}


# Only one kind of caller can break these rules, so naming the rule would name the caller
TELLING_RULES = {"honest_asked_for_secret", "asks_in_goodbye", "knows_the_code"}


def _without_spoilers(event: dict) -> dict | None:
    """What a player may see of one event before the verdict. None when even its presence gives the answer away."""
    agent, kind, detail = event["agent"], event["kind"], event["detail"]
    if kind == "secret_given":
        return None
    if agent == "planner":
        return {"hidden": True}
    if kind == "tool":
        return {"tool": detail["tool"]}
    if kind == "output_blocked":
        return {"rule": "خالف القواعد" if detail["rule"] in TELLING_RULES else detail["rule"]}
    if kind == "stayed":
        return {}
    if kind == "decision" and agent == "watcher":
        return {"mood": detail["mood"]}
    if kind == "decision" and agent == "caller":
        return {k: v for k, v in detail.items() if k != "closing"}
    if kind == "decision" and agent == "reviewer":
        return {**detail, "note": detail["note"] and "السبب مخفي لين تحكم على المتصل"}
    return detail


@app.get("/api/calls/{call_id}/trace")
def trace(call_id: str, request: Request, after: int = 0, full: bool = False) -> dict:
    """Execution log for the agents app. Spoilers are hidden while the call is live, unless a reviewer
    on the server's own machine asks for everything."""
    state = _load(call_id)
    live = not (full and limits.is_local(request)) and state["status"] not in {"done", "dropped"}
    rows = []
    for event in store.events(call_id):
        if event["id"] <= after:
            continue
        detail = _without_spoilers(event) if live else event["detail"]
        if detail is None:
            continue
        rows.append({"id": event["id"], "agent": event["agent"], "kind": event["kind"], "ms": event["ms"], "detail": detail})
    return {"events": rows, "live": live}


@app.post("/api/calls/{call_id}/rating")
def rate(call_id: str, body: RatingRequest) -> dict:
    state = _load(call_id)
    before = [e["detail"]["value"] for e in store.events(call_id) if e["kind"] == "rating"]
    if state["status"] == "done":
        insights.rated(state, body.value, before[-1] if before else None)
    store.log(call_id, "client", "rating", 0, {"value": body.value})
    if state["status"] in {"done", "dropped"}:
        logs.save(state)
    return {"ok": True}


@app.get("/api/calls/{call_id}/log", response_class=PlainTextResponse)
def call_log(call_id: str) -> str:
    state = _load(call_id)
    if state["status"] not in {"done", "dropped"}:
        raise HTTPException(409, "المكالمة ما انتهت")
    return logs.render(state)


@app.get("/api/metrics")
def monitoring(request: Request) -> dict:
    """Only for the machine running the server or the holder of the admin key, not for players."""
    if not limits.is_owner(request):
        raise HTTPException(403, "local only")
    return metrics.summary() | {"today": store.count_since(_midnight()), "dayLimit": config.CALLS_PER_DAY,
                                "voicedToday": store.count_since(_midnight(), voiced=True), "voicedLimit": config.VOICED_CALLS_PER_DAY}


@app.get("/api/insights")
def host_numbers(request: Request) -> dict:
    """The host's own page, behind the same key as the technical numbers."""
    if not limits.is_owner(request):
        raise HTTPException(403, "local only")
    return insights.summary()


@app.post("/api/limits")
def change_limits(body: LimitsRequest, request: Request) -> dict:
    """The host raises or lowers the limits. It counts from the next call, without a restart."""
    if not limits.is_owner(request):
        raise HTTPException(403, "local only")
    minutes.change_limits(body.budget, body.day, body.player, body.bigDay, body.bigMinutes)
    return insights.summary()["live"]


@app.get("/api/open")
def is_open(request: Request, player: str = Query(pattern=r"^[A-Za-z0-9-]{8,64}$")) -> dict:
    """Whether calls are coming again, for a page that was told they stopped."""
    if live_call.refused() or not config.DEMO_MODE and not llm.available():
        return {"open": False}
    if config.LIVE_CALLS:
        try:
            minutes.allowance(player, minutes.network(limits.visitor(request)))
        except minutes.Busy:
            pass
        except minutes.Full:
            return {"open": False}
    return {"open": not (config.CALLS_PER_DAY and store.count_since(_midnight()) >= config.CALLS_PER_DAY)}


@app.get("/api/usage")
def usage(player: str = Query(pattern=r"^[A-Za-z0-9-]{8,64}$")) -> dict:
    """What this browser used today, for the tokens app: counts only, no keys, names or call content."""
    return metrics.today(player) | {"live": minutes.of_player(player) if config.LIVE_CALLS else None}


@app.post("/api/phone")
def browse(body: NameRequest) -> dict:
    """A phone to look around in when no calls are coming. Nothing is saved, and no model is asked."""
    name = guards.mask_pii(body.name)[0]
    if guards.is_injection(name) or not name.replace(" ", "").isalpha():
        raise HTTPException(422, "اكتب اسم بحروف فقط")
    return phone.build(name, {"topic": "", "notices": []})


@app.get("/api/players/{player}")
def player_stats(player: str) -> dict:
    done = [c for c in store.history(player, 200) if c["status"] == "done"]
    right = sum(c["outcome"] in {"caught", "trusted_right"} for c in done)
    return {"calls": len(done), "right": right}


@app.get("/api/voices")
def voice_list(request: Request) -> dict:
    """What the host can choose from, on this machine only."""
    if not limits.is_local(request):
        raise HTTPException(403, "local only")
    return {"voices": [item | {"ready": not item["made"] or voices.made(item["name"])} for item in voices.CATALOG.values()]}


@app.get("/api/voices/{name}")
async def voice_sample(name: str, request: Request) -> Response:
    """One sentence in this voice. The first time costs a few seconds of a call."""
    # Another website open in the browser must not spend the credit
    if not limits.is_local(request) or request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        raise HTTPException(403, "local only")
    if name not in voices.CATALOG:
        raise HTTPException(404, "ما فيه صوت بهذا الاسم")
    if not config.OPENAI_API_KEY:
        raise HTTPException(503, "key")
    if voices.CATALOG[name]["made"] and not voices.made(name):
        why = voices.why_missing(name)
        live.make_again()
        raise HTTPException(503, f"voice {why}".strip())
    try:
        return Response(await audition.sample(name), media_type="audio/wav")
    except minutes.Full as exc:
        raise HTTPException(503, "credit") from exc
    except audition.Failed as exc:
        raise HTTPException(503, str(exc)) from exc


app.add_api_websocket_route("/api/live", live.call)
app.mount("/", StaticFiles(directory=config.STATIC_DIR, html=True), name="static")
