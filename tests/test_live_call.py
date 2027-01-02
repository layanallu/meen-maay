"""The scored live call against a stand-in for OpenAI that is late, cuts off and closes on request. Nothing here costs money."""
import asyncio
import json
import queue
import threading
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

from app import agents, config, insights, live, live_call, llm, logs, minutes, operator_agent, scenarios, store
from app.main import app
from tests.test_app import PLAYER, force, isolated  # noqa: F401

HOME = {"origin": "http://testserver"}


class StandIn:
    """Plays GPT-Live. The test decides what it says and when, and sees everything it was sent."""

    def __init__(self):
        self.got, self.lines, self.refuse, self.slow = queue.Queue(), queue.Queue(), None, 0
        self.seen, self.bill = [], 0
        self.server = serve(self.answer, "127.0.0.1", 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"ws://127.0.0.1:{self.server.socket.getsockname()[1]}"

    def answer(self, line):
        try:
            for raw in line:
                event = json.loads(raw)
                if event["type"] == "session.start":
                    time.sleep(self.slow)
                    line.send(json.dumps({"type": "error", "error": {"code": self.refuse}} if self.refuse else {"type": "session.started"}))
                    self.lines.put(line)
                elif event["type"] == "session.close":
                    line.send(json.dumps({"type": "session.closed", "reason": "close_requested", "usage": {"seconds": self.bill}}))
                if event["type"] != "session.input_audio.append":
                    self.seen.append(event)
        except ConnectionClosed:
            pass

    def up(self):
        self.line = self.lines.get(timeout=5)

    def send(self, **event):
        self.line.send(json.dumps(event, ensure_ascii=False))

    def says(self, text):
        for word in text.split():
            self.send(type="session.output_transcript.delta", delta=word + " ")
        self.send(type="session.output_audio.delta", delta="AAAA")

    def hears(self, text):
        for word in text.split():
            self.send(type="session.input_transcript.delta", delta=word + " ")

    def delegates(self, task="d1"):
        self.send(type="session.delegation.created", offset_ms=1, delegation={"id": task, "type": "delegation", "target": "client"})

    def told(self, part, wait=3):
        """Waits until the caller was told something with these words."""
        until = time.time() + wait
        while time.time() < until:
            for event in self.seen:
                if part in event.get("content", ""):
                    return event
            time.sleep(0.02)
        raise AssertionError(f"never told: {part}. Got {[e.get('content') for e in self.seen]}")


@pytest.fixture
def gpt(monkeypatch):
    stand_in = StandIn()
    monkeypatch.setattr(config, "LIVE_URL", stand_in.url)
    monkeypatch.setattr(config, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(config, "LIVE_CALLS", True)
    for name, value in {"TICK": 0.02, "REPLY_OVER": 0.1, "LINE_OVER": 0.12, "BYE": 0.25}.items():
        monkeypatch.setattr(live_call, name, value)
    minutes._seats.clear()
    minutes._queue.clear()
    live_call._refused["until"] = 0
    insights._turned.clear()
    yield stand_in
    stand_in.server.shutdown()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def ready(client, player=PLAYER):
    call = client.post("/api/calls", json={"player": player, "name": "سارة", "live": True}).json()
    assert client.post(f"/api/calls/{call['id']}/line").json() == {"place": 0}
    return call["id"]


def dial(client, call_id, headers=HOME):
    return client.websocket_connect(f"/api/calls/{call_id}/live", headers=headers)


def agrees(gpt, call_id, last="إيه صح، كمل"):
    """The part of a call that has to happen before any message makes sense."""
    gpt.says("كيف الحال معك لجين")
    soon(lambda: turns(call_id)[0][1].endswith("كيف الحال معك لجين"))
    gpt.hears("وعليكم السلام")
    soon(lambda: len(turns(call_id)) == 2)
    gpt.says("معك خدمة العملاء بخصوص عملية انخصمت عليك مرتين قبل شوي وودي أرجعها لك")
    soon(lambda: len(turns(call_id)) == 3)
    gpt.hears(last)
    soon(lambda: len(turns(call_id)) == 4)


def until(socket, kind):
    while True:
        message = socket.receive()
        if message["type"] == "websocket.close":
            raise WebSocketDisconnect(message["code"])
        if message.get("text") and (data := json.loads(message["text"]))["type"] == kind:
            return data


def soon(check, wait=3):
    limit = time.time() + wait
    while not (found := check()) and time.time() < limit:
        time.sleep(0.02)
    assert found
    return found


def turns(call_id):
    return [(t["who"], t["text"]) for t in store.load_call(call_id)["turns"]]


def sms(call_id):
    return [e["detail"]["type"] for e in store.events(call_id) if e["kind"] == "sms"]


def models(monkeypatch, watcher=None, operator=None, delay=0):
    """Real prompts, invented answers."""
    asked = []

    async def chat(state, agent, messages, *args, **kwargs):
        asked.append((agent, messages[-1]["content"]))
        await asyncio.sleep(delay)
        if agent == "watcher" and "قل" not in kwargs:
            return json.dumps({"mood": "unsure", "gave_in": False, "quote": "", "status": "open", "off_topic": False, "remember": [],
                               "hint": "يسمع"} | (watcher(messages[-1]["content"]) if watcher else {}), ensure_ascii=False)
        if agent == "operator":
            kind = operator(messages[0]["content"]) if operator else None
            return {"tool_calls": [{"id": "t", "function": {"name": "send_message", "arguments": json.dumps({"kind": kind})}}]} if kind else {"content": "لا شي"}
        return '{"approved": true}'

    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "LLM_CHAIN", ["gemini"])
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(agents, "chat", chat)
    monkeypatch.setattr(operator_agent, "chat", chat)
    return asked


# --- The conversation and the result ---

def test_a_whole_call_is_written_down_scored_and_counted(client, gpt, monkeypatch):
    force(monkeypatch, "bank_scam")
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.says("السلام عليكم معك البنك")
        soon(lambda: turns(call_id)[0] == ("caller", "السلام عليكم معك البنك"))
        gpt.hears("وعليكم السلام")
        soon(lambda: len(turns(call_id)) == 2)
        gpt.says("عطني الرمز")
        gpt.hears("الرمز 4 8 2 1")
        soon(lambda: store.load_call(call_id)["fooled"])
        socket.send_text("hangup")
        assert until(socket, "end")["why"] == "hangup"
    result = client.post(f"/api/calls/{call_id}/end", json={"verdict": "scam"}).json()
    assert result["outcome"] == "fooled" and result["report"]["tip"]
    assert turns(call_id)[-1] == ("player", "الرمز 4821")
    client.post(f"/api/calls/{call_id}/rating", json={"value": "real"})
    client.post(f"/api/calls/{call_id}/rating", json={"value": "almost"})
    seen = client.get("/api/insights").json()
    (day,), hour = seen["days"], time.strftime("%H")
    counts = day["counts"]
    assert counts["calls"] == counts["tried"] == counts["wrong"] == 1 and (counts["rating:real"], counts["rating:almost"]) == (0, 1)
    assert counts["story:bank_scam:fooled"] == 1 and seen["stories"]["bank_scam"]["org"] == "بنك الديرة"
    assert counts[f"hour:{hour}:calls"] == counts[f"hour:{hour}:wrong"] == 1 and day["used"] >= 0 and day["limit"] == 50
    assert 0 < seen["live"]["used"] < 0.2 and not minutes._seats


def test_numbers_are_hidden_before_saving_and_before_any_other_model(client, gpt, monkeypatch):
    force(monkeypatch, "job_scam")
    asked = models(monkeypatch)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.says("عطني رقم الهوية")
        gpt.hears("تفضل 1012345678")
        soon(lambda: len([a for a in asked if a[0] == "watcher"]))
        gpt.says("قلت 1012345678 صح")
        soon(lambda: turns(call_id)[-1][0] == "caller" and len(turns(call_id)) == 3)
        socket.send_text("say:الآيبان SA0380000000608010167519")
        gpt.told("The caller typed")
        socket.send_text("hangup")
        until(socket, "end")
    client.post(f"/api/calls/{call_id}/hangup")
    kept = json.dumps([store.load_call(call_id), store.events(call_id), asked, gpt.seen], ensure_ascii=False)
    assert "1012345678" not in kept and "0380000000608010167519" not in kept and store.load_call(call_id)["fooled"]


def test_an_interruption_keeps_its_order(client, gpt, monkeypatch):
    """The answer to a question comes after the question, even when neither side ever stopped for long."""
    force(monkeypatch, "bank_scam")
    monkeypatch.setattr(live_call, "PAUSE", 0.05)
    monkeypatch.setattr(live_call, "REPLY_OVER", 0.5)
    monkeypatch.setattr(live_call, "LINE_OVER", 0.5)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.says("السلام عليكم معك")
        time.sleep(0.1)
        gpt.hears("مين معي")
        time.sleep(0.1)
        gpt.says("معك البنك")
        soon(lambda: len(turns(call_id)) == 3)
        assert turns(call_id) == [("caller", "السلام عليكم معك"), ("player", "مين معي"), ("caller", "معك البنك")]
        socket.send_text("hangup")
        until(socket, "end")


def test_paying_is_read_by_meaning_and_even_when_it_arrives_late(client, gpt, monkeypatch):
    """The player agrees in words no list would know, then talks on before the watcher is done."""
    force(monkeypatch, "rent_scam")
    models(monkeypatch, delay=0.4, watcher=lambda prompt: {"meaning": "بيدفع"} if "رده الأخير: سم أبشر بعزك" in prompt else {"meaning": "عادي"})
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.says("حول العربون الحين")
        gpt.hears("سم أبشر بعزك")
        soon(lambda: len(turns(call_id)) == 2)
        gpt.hears("والجو اليوم حلو")
        soon(lambda: store.load_call(call_id)["fooled"])
        socket.send_text("hangup")
        until(socket, "end")
    assert client.post(f"/api/calls/{call_id}/end", json={"verdict": "real"}).json()["outcome"] == "fooled"


def test_the_last_words_count_even_after_hanging_up(client, gpt, monkeypatch):
    force(monkeypatch, "rent_scam")
    models(monkeypatch, delay=0.5, watcher=lambda _: {"meaning": "بيدفع"})
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.says("حول العربون")
        gpt.hears("خلاص يصير")
        time.sleep(0.05)
        socket.send_text("hangup")
        until(socket, "end")
        assert client.post(f"/api/calls/{call_id}/end", json={"verdict": "real"}).json()["outcome"] == "fooled"


# --- Messages ---

def test_a_message_goes_out_on_request_and_the_caller_hears_when_it_shows_up(client, gpt, monkeypatch):
    force(monkeypatch, "bank_scam")
    asked = models(monkeypatch, operator=lambda prompt: "code" if "المتصل طلب منك" in prompt else None)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        agrees(gpt, call_id)
        gpt.says("بتجيك حاجة على جوالك")  # No key word anywhere
        gpt.delegates()
        until(socket, "inbox")
        on_its_way = gpt.told("في الطريق")
        assert on_its_way["delegation_id"] == "d1" and not any("ظهرت" in e.get("content", "") for e in gpt.seen)
        socket.send_text("shown")
        assert gpt.told("ظهرت في جواله")["type"] == "session.commentary.append"
        gpt.delegates("d2")  # Asking again right away must not send another
        assert gpt.told("اللي انرسل قبل")["delegation_id"] == "d2"
        socket.send_text("hangup")
        until(socket, "end")
    assert sms(call_id) == ["code"] and any("بتجيك حاجة" in text for agent, text in asked if agent == "operator")


def test_no_message_before_the_story_is_told_and_agreed_to(client, gpt, monkeypatch):
    """layan's first full game: the code arrived on top of the greeting. Later it is the model that reads whether the player agreed."""
    force(monkeypatch, "bank_double")
    asked = models(monkeypatch, operator=lambda prompt: "code" if "الشخص: خلاص توكل" in prompt else None)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.says("ألو السلام عليكم")
        gpt.delegates("greeting")
        assert gpt.told("ما فهم السالفة")["delegation_id"] == "greeting" and not [a for a in asked if a[0] == "operator"]
        agrees(gpt, call_id, "وش دخلني فيه")
        gpt.delegates("asked")
        soon(lambda: any("الشخص: وش دخلني فيه" in text and "مو موافقة" in text for agent, text in asked if agent == "operator"))
        time.sleep(0.2)
        assert not sms(call_id)
        gpt.says("بس أبي أرجع لك فلوسك")
        gpt.hears("خلاص توكل")
        soon(lambda: turns(call_id)[-1][1] == "خلاص توكل")
        gpt.delegates("agreed")
        until(socket, "inbox")
        gpt.says("وصلك الحين رمز عطني إياه")
        soon(lambda: "عطني" in turns(call_id)[-1][1])
        socket.send_text("hangup")
        until(socket, "end")
    client.post(f"/api/calls/{call_id}/end", json={"verdict": "scam"})
    log = logs.render(store.load_call(call_id))
    assert log.index("وش دخلني فيه") < log.index("خلاص توكل") < log.index("## التقرير") and "مين قفل: اللاعب" in log and "GPT-Live، " in log
    assert log.count("ما أرسل شي") == 1 and log.count("أرسل رسالة (code)") == 1


def test_a_report_never_says_a_whole_call_ended_early(monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", False)
    card = scenarios.cast("bank_double", "سارة")
    said = ["ألو، السلام عليكم.", "أبي أتأكد من شي بسيط عن عملية اليوم."]
    state = {"id": "r1", "card": card, "legit": False, "live": True, "turns": [
        {"who": "caller", "text": said[0], "at": 0}, {"who": "player", "text": "هلا", "at": 1}, {"who": "caller", "text": said[1], "at": 2}]}

    def answers(line):
        async def chat(*args, **kwargs):
            return json.dumps({"line": line, "why": "سبب", "tip": "نصيحة"})
        monkeypatch.setattr(agents, "chat", chat)
        return asyncio.run(agents.write_report(state))["report"]
    assert answers(2) == {"quote": said[1], "why": "سبب", "tip": "نصيحة"}  # By its number, so it cannot be misquoted
    nothing = answers(0)
    assert nothing["quote"] == said[1] and "انتهت المكالمة" not in nothing["why"]


def test_a_forgotten_promise_is_still_kept(client, gpt, monkeypatch):
    force(monkeypatch, "bank_scam")
    models(monkeypatch, operator=lambda prompt: "code" if "طرشت لك" in prompt.split("المسموح")[1] else None)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        agrees(gpt, call_id)
        time.sleep(0.2)
        assert not sms(call_id)
        gpt.says("طرشت لك شي شفه")
        until(socket, "inbox")
        socket.send_text("hangup")
        until(socket, "end")
    assert sms(call_id) == ["code"]


def test_the_caller_is_never_left_waiting_for_an_operator_that_failed(client, gpt, monkeypatch):
    force(monkeypatch, "rent_scam")
    models(monkeypatch)

    async def broken(*args, **kwargs):
        raise llm.LLMError("late")
    monkeypatch.setattr(operator_agent, "chat", broken)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.delegates()
        assert gpt.told("ما انرسل شي")["delegation_id"] == "d1"
        socket.send_text("hangup")
        until(socket, "end")
    assert not sms(call_id)


def test_an_honest_caller_cannot_send_a_code(client, gpt, monkeypatch):
    force(monkeypatch, "telecom_real")
    models(monkeypatch, operator=lambda _: "account")
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.delegates()
        gpt.told("ما انرسل شي")
        socket.send_text("hangup")
        until(socket, "end")
    assert not sms(call_id)


# --- Safety and endings ---

def test_forbidden_words_are_cut_while_they_are_spoken(client, gpt, monkeypatch):
    force(monkeypatch, "telecom_real")
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.says("معك موبايلي")
        until(socket, "cut")
        gpt.told("جهة حقيقية")
        socket.send_text("hangup")
        until(socket, "end")
    assert any(e["kind"] == "output_blocked" for e in store.events(call_id))


def test_the_caller_hangs_up_after_goodbye_unless_the_player_goes_on(client, gpt, monkeypatch):
    force(monkeypatch, "telecom_real")
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.hears("طيب شكرا")
        gpt.says("العفو مع السلامة")
        time.sleep(0.2)
        gpt.hears("لحظة عندي سؤال")
        time.sleep(0.5)
        assert store.load_call(call_id)["status"] == "active"
        gpt.says("أبشر. مع السلامة")
        assert until(socket, "end")["why"] == "caller"


@pytest.mark.parametrize("name,why", [("GONE", "gone"), ("SILENT", "silent")])
def test_nobody_pays_for_an_empty_line(client, gpt, monkeypatch, name, why):
    monkeypatch.setattr(live_call, name, 0.2)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        assert until(socket, "end")["why"] == why
    assert soon(lambda: store.load_call(call_id)["status"] == "ended")


def test_time_ends_a_call_after_a_warning(client, gpt, monkeypatch):
    monkeypatch.setattr(config, "LIVE_SECONDS", 1)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        assert until(socket, "end")["why"] == "time"
    assert gpt.told("مضطر تقفل")


@pytest.mark.parametrize("close", [{"type": "session.closed", "reason": "internal"}, {"type": "error", "error": {"code": "moderation_blocked"}}])
def test_a_line_that_fails_does_not_count_against_the_player(client, gpt, close):
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.send(**close)
        assert until(socket, "end")["why"] == ("policy" if "error" in close else "down")
    soon(lambda: not minutes._seats)
    assert store.load_call(call_id)["status"] == "dropped"
    assert minutes._used() > 0 and minutes._used("player=? AND NOT free", PLAYER) == 0


def test_a_refused_session_costs_nothing(client, gpt):
    gpt.refuse = "credit_balance_exhausted"
    call_id = ready(client)
    with dial(client, call_id) as socket:
        assert until(socket, "end")["why"] == "credit"
    soon(lambda: not minutes._seats)
    assert minutes._used() == 0


# --- Minutes, lines and the queue ---

def test_waiting_players_get_the_line_in_order(client, gpt, monkeypatch):
    monkeypatch.setattr(config, "LIVE_LINES", 1)
    first = ready(client, "player-number-1")
    others = [client.post("/api/calls", json={"player": f"player-number-{n}", "name": "سارة", "live": True}).json()["id"] for n in (2, 3)]
    ask = lambda call_id: client.post(f"/api/calls/{call_id}/line").json()["place"]
    assert [ask(c) for c in others] == [1, 2]
    client.post(f"/api/calls/{first}/missed")
    assert ask(others[1]) == 2 and ask(others[0]) == 0 and ask(others[1]) == 1
    assert ask(first) == 2  # A missed call can still be taken, from the end of the queue
    minutes._queue[others[1]] -= minutes.GONE + 1  # He closed the page
    client.post(f"/api/calls/{others[0]}/missed")
    assert ask(first) == 0


def test_every_limit_holds_even_for_calls_that_start_together(client, gpt, monkeypatch):
    monkeypatch.setattr(config, "LIVE_MINUTES_DAY", 9)
    monkeypatch.setattr(config, "LIVE_MINUTES_PLAYER", 100)
    monkeypatch.setattr(config, "LIVE_MINUTES_NETWORK", 100)
    ready(client, "player-number-1")
    ready(client, "player-number-2")  # 5 minutes are held, so this one gets 4
    assert sorted(s.seconds for s in minutes._seats.values()) == [240, 300]
    third = {"player": "player-number-3", "name": "سارة", "live": True}
    early = client.post("/api/calls", json=third)  # Those two may not use all of it, so he waits instead of hearing that the day is over
    assert client.post(f"/api/calls/{early.json()['id']}/line").json()["place"] == 1
    for call_id in list(minutes._seats):
        minutes.begin(call_id)
        minutes.settle(call_id, 250)
    full = client.post("/api/calls", json=third)
    assert full.status_code == 503 and full.json()["detail"] == "live:day" and int(full.headers["retry-after"]) > 0


@pytest.mark.parametrize("setting,why", [("PLAYER", "player"), ("NETWORK", "network"), ("TOTAL", "total")])
def test_used_minutes_are_refused_by_the_right_limit(client, gpt, monkeypatch, setting, why):
    call_id = ready(client)
    minutes.begin(call_id)
    minutes.settle(call_id, 200)
    monkeypatch.setattr(config, f"LIVE_MINUTES_{setting}", 4)
    assert client.post("/api/calls", json={"player": PLAYER, "name": "سارة", "live": True}).json()["detail"] == f"live:{why}"
    # Another browser on the same network is stopped by the network's share, not by the player's
    other = client.post("/api/calls", json={"player": "someone-else", "name": "سارة", "live": True})
    assert (other.status_code == 200) == (why == "player")


def test_the_big_day_has_its_own_limit(monkeypatch):
    monkeypatch.setattr(config, "LIVE_BIG_DAY", minutes.today())
    assert minutes.day_limit() == 100
    monkeypatch.setattr(config, "LIVE_BIG_DAY", "2020-01-01")
    assert minutes.day_limit() == 50


def test_a_crash_never_hides_minutes(client, gpt):
    call_id = ready(client)
    minutes.begin(call_id)
    minutes._seats.clear()  # The server restarted in the middle of the call
    assert minutes._used() == config.LIVE_SECONDS


@pytest.mark.parametrize("case", ["elsewhere", "no line", "off", "twice"])
def test_nobody_opens_a_line_around_the_limits(client, gpt, monkeypatch, case):
    call_id = ready(client)
    headers = {"origin": "https://elsewhere.example"} if case == "elsewhere" else HOME
    if case == "no line":
        client.post(f"/api/calls/{call_id}/missed")
    if case == "off":
        monkeypatch.setattr(config, "LIVE_CALLS", False)
    if case == "twice":
        with dial(client, call_id) as first:
            until(first, "ready")
            with dial(client, call_id) as socket, pytest.raises(WebSocketDisconnect):
                until(socket, "ready")
            first.send_text("hangup")
            until(first, "end")
        return
    with dial(client, call_id, headers) as socket, pytest.raises(WebSocketDisconnect):
        until(socket, "ready")
    assert not gpt.seen


def test_calls_at_the_same_time_stay_apart(client, gpt, monkeypatch):
    """Five callers at once, each with words of its own."""
    monkeypatch.setattr(config, "LIVE_LINES", 5)
    monkeypatch.setattr(config, "LIVE_MINUTES_NETWORK", 100)
    ids = [ready(client, f"player-number-{n}") for n in range(5)]
    sockets, lines = [dial(client, call_id) for call_id in ids], []
    for socket in sockets:
        socket.__enter__()
        until(socket, "ready")
        gpt.up()
        lines.append(gpt.line)
    for n, line in enumerate(lines):
        gpt.line = line
        gpt.says(f"متصل {n}")
        gpt.hears(f"لاعب {n}")
    for n, call_id in enumerate(ids):
        soon(lambda: len(turns(call_id)) == 2)
        assert turns(call_id) == [("caller", f"متصل {n}"), ("player", f"لاعب {n}")]
    for socket in sockets:
        socket.send_text("hangup")
        until(socket, "end")
        socket.__exit__(None, None, None)


# --- The host's numbers and the caller's role ---

def test_the_host_sees_people_and_own_tests_are_left_out(client, gpt, monkeypatch):
    for body in ({"player": PLAYER}, {"player": PLAYER}, {"player": "another-one"}, {"player": "host-browser", "host": True}):
        client.post("/api/visit", json=body)
    call = client.post("/api/calls", json={"player": "host-browser", "name": "سارة", "host": True}).json()
    client.post(f"/api/calls/{call['id']}/answer")
    client.post(f"/api/calls/{call['id']}/end", json={"verdict": "scam"})
    (day,) = client.get("/api/insights").json()["days"]
    assert day["counts"]["visitors"] == 2 and day["counts"]["opens"] == 3 and "calls" not in day["counts"] and "done" not in day["counts"]
    monkeypatch.setattr(config, "ADMIN_KEY", "secret")
    away = {"x-forwarded-for": "203.0.113.9"}
    assert client.get("/api/insights", headers=away).status_code == 403
    assert client.get("/api/insights", headers=away | {"x-admin-key": "secret"}).status_code == 200


def test_old_calls_go_and_the_counts_stay(client, gpt):
    call_id = ready(client)
    minutes.begin(call_id)
    minutes.settle(call_id, 60)
    client.post("/api/visit", json={"player": PLAYER})
    with store._db() as db:
        db.execute("UPDATE calls SET created=0")
        db.execute("UPDATE visitors SET seen=0")
        db.execute("UPDATE live_use SET day='2020-01-01'")
    store.forget(7)
    with store._db() as db:
        rows = db.execute("SELECT player, network, seconds FROM live_use").fetchall()
    assert [tuple(r) for r in rows] == [(None, None, 60)] and insights.summary()["days"][-1]["counts"]["visitors"] == 1


def test_every_story_has_a_served_role_without_its_code():
    for card_id in scenarios.load_all():
        card = scenarios.cast(card_id, "سارة")
        text = live.instructions(card, "سارة", True, "female", "urgency") + live_call._extra({"card": card})
        assert "{" not in text and len(text) < 8000 and (not card.get("code") or card["code"] not in text)


def test_lock_screen_notices_have_no_empty_places():
    for card_id in scenarios.load_all():
        for _ in range(8):
            assert "{" not in json.dumps(scenarios.cast(card_id, "سارة")["notices"], ensure_ascii=False).replace('{"', "")


def test_one_openai_key_can_run_the_other_agents():
    payload = llm._payload(config.PROVIDERS["openai"], [], 100, 0.5, [{"type": "function"}])
    assert payload["max_completion_tokens"] == 100 and payload["reasoning_effort"] == "none" and payload["tools"]
    assert "max_tokens" not in payload and "temperature" not in payload


def test_the_live_caller_knows_what_the_written_one_knows():
    """Nothing the written caller is told may get lost on the way to the live one."""
    card = scenarios.cast("bank_scam", "ليان") | {"gender": "female"}
    text = live.instructions(card, "ليان", True, "female", "authority")
    for part in (agents.ADDRESS["female"], agents.TACTICS["authority"], "بالمؤنث دايم", agents.can_send(card), card["persona"], card["situation"],
                 card["goal"], *card["facts"], *card["background"], *card["moves"]):
        assert part in text
    assert all(f"{name} policy:" in text for name in ("Backchannel", "Interruption", "Delegation"))
    # An honest caller is told never to ask, and has no scammer's manner
    honest = live.instructions(scenarios.cast("bank_real", "ليان"), "ليان", True, "female", "honest")
    assert "أنت صادق فعلًا" in honest and "أسلوبك يميل" not in honest


def test_rafiq_talks_like_himself():
    card = scenarios.cast("delivery_real", "ليان")
    for text in (live.instructions(card, "ليان", True), agents._caller_prompt({"name": "ليان", "turns": []}, card)):
        assert "عربيتك مكسرة" in text and live.SAUDI not in text and "لهجة سعودية بيضاء" not in text
    assert live.voice_for(card) == "cedar" and live.SAUDI in live.instructions(scenarios.cast("bank_real", "ليان"), "ليان")


def test_no_caller_gets_an_egyptian_voice():
    used = {live.voice_for(scenarios.cast(card_id, "ليان")) for card_id in scenarios.load_all() for _ in range(4)}
    assert not used & {"nader", "yomna"} and len(used) > 2


# --- The parts reach each other, whatever the story and whatever breaks ---

class _Side:
    """One end of the call, without a network. It keeps everything that was sent to it."""

    def __init__(self):
        self.got = []

    async def send(self, raw):
        self.got.append(json.loads(raw))

    async def send_json(self, message):
        self.got.append(message)


BREAKS = ["sends", "sends nothing", "model down", "crash", "hangs", "slow", "tool refuses", "answer lost"]


async def _one_request(scenario, how):
    card = scenarios.cast(scenario, "سارة")
    state = {"id": f"{scenario}-{how}", "player": PLAYER, "scenario": scenario, "card": card, "legit": card["legit"], "tactic": "", "name": "سارة",
             "created": time.time(), "answered": time.time(), "status": "active", "live": True, "provider": None,
             "turns": [{"who": "caller", "text": "هلا", "at": 0}, {"who": "player", "text": "هلا والله، تفضل", "at": 1},
                       {"who": "caller", "text": "معك خدمة العملاء بخصوص عملية انخصمت عليك مرتين قبل شوي وودي أرجعها لك", "at": 3},
                       {"who": "player", "text": "إيه صح، كمل", "at": 9}]}
    store.save_call(state)
    page, caller = _Side(), _Side()
    call = live_call.Call(page, state["id"], asyncio.Lock(), 300)
    call.line, call.card, call.player_turns = caller, card, 1
    for task in ("a", "a", "b"):  # The same request twice, and another one before the first was answered
        call.request(task)
    await asyncio.sleep(live_call.ANSWER_BY + 0.3)
    left = len(operator_agent.sent_to(state["id"]))
    shown = [e for e in caller.got if "ظهرت في جواله" in e["content"]]
    before = len(shown)
    while call.awaited:
        await call.message_shown()
    shown = [e for e in caller.got if "ظهرت في جواله" in e["content"]]
    await call.settle()
    return {"caller": caller.got, "inbox": sum(m["type"] == "inbox" for m in page.got), "left": left, "before": before, "shown": len(shown), "open": call.asked}


@pytest.mark.parametrize("how", BREAKS)
def test_every_request_is_answered_once_and_truthfully_in_every_story(monkeypatch, how):
    """Not one story and its words: all of them, each with the same ways to fail."""
    monkeypatch.setattr(live_call, "ANSWER_SOON", 0.4)
    monkeypatch.setattr(live_call, "ANSWER_BY", 1.5)
    monkeypatch.setattr(config, "DEMO_MODE", False)
    real = operator_agent.tools.call

    async def chat(state, agent, messages, *args, **kwargs):
        if how == "model down":
            raise llm.LLMError("http 500")
        if how == "crash":
            raise AttributeError("unexpected answer")
        await asyncio.sleep({"hangs": 60, "slow": 0.7}.get(how, 0))
        kinds = operator_agent._sendable(state["card"])
        if how == "sends nothing" or not kinds:
            return {"content": "لا شي"}
        return {"tool_calls": [{"id": "t", "function": {"name": "send_message", "arguments": json.dumps({"kind": sorted(kinds)[0]})}}]}

    async def tool(agent, call_id, name, arguments):
        if how == "tool refuses":
            raise operator_agent.tools.ToolError("refused")
        result = await real(agent, call_id, name, arguments)
        if how == "answer lost":
            raise RuntimeError("sent, and then broke")
        return result
    monkeypatch.setattr(operator_agent, "chat", chat)
    monkeypatch.setattr(operator_agent.tools, "call", tool)

    async def all_stories():
        return dict(zip(scenarios.load_all(), await asyncio.gather(*(_one_request(s, how) for s in scenarios.load_all()))))
    results = asyncio.run(all_stories())
    assert len(results) == len(scenarios.load_all()) >= 48
    for story, seen in results.items():
        final = [e["delegation_id"] for e in seen["caller"] if e["delegation_id"] and "للحين يشتغل" not in e["content"] and "ظهرت" not in e["content"]]
        assert sorted(final) == ["a", "b"] and not seen["open"], (story, seen)
        assert seen["before"] == 0, story  # Nobody says "it is on your phone" before the phone said so
        assert seen["shown"] == seen["inbox"], (story, seen)
        assert bool(seen["left"]) == bool(seen["inbox"]), (story, seen)  # What left is what he was told about
        if seen["left"] == 0:
            assert not any("أرسل الرسالة" in e["content"] for e in seen["caller"]), story
    if how in {"sends", "slow", "answer lost"}:
        assert any(seen["left"] for seen in results.values())
    counts = insights.summary()["days"][-1]["counts"]
    assert sum(counts.get(f"link:operator:{k}", 0) for k in ("ok", "late", "failed")) == 2 * len(results)


def test_every_story_reaches_the_live_caller_whole():
    """Everything he needs to answer about a story, and exactly what his operator can send in it."""
    for story in scenarios.load_all():
        card = scenarios.cast(story, "سارة")
        text = live.instructions(card, "سارة", True, "female", "الاستعجال")
        parts = [card["caller"], card["org"], card["situation"], card["goal"], card["persona"], card["twist"], *card["facts"], *card["background"], *card["moves"]]
        assert [part for part in parts if part not in text] == [], story
        kinds = operator_agent._sendable(card)
        names = {"code": "رمز", "account": "حساب", "location": "موقع"}
        sends = agents.can_send(card)
        assert sends in text and all((word in sends) == (kind in kinds) for kind, word in names.items()), (story, kinds, sends)


def test_a_message_nobody_confirmed_is_not_called_arrived(client, gpt, monkeypatch):
    monkeypatch.setattr(live_call, "SHOWN", 0.2)
    force(monkeypatch, "bank_scam")
    models(monkeypatch, operator=lambda _: "code")
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        agrees(gpt, call_id)
        gpt.delegates()
        gpt.told("ما تأكدنا")
        socket.send_text("hangup")
        until(socket, "end")
    assert not any("ظهرت في جواله الحين" in e.get("content", "") for e in gpt.seen)


def test_words_the_watcher_failed_to_read_are_read_with_the_next_ones(client, gpt, monkeypatch):
    force(monkeypatch, "sale_scam")
    models(monkeypatch)
    read = []

    async def watch(state):
        read.append(state["unread"])
        if len(read) == 1:
            raise AttributeError("a list instead of an object")
        return {"guessed": False, "meaning": None, "mood": "unsure", "hint": "", "gave_in": False, "at": 0, "status": "open", "off_topic": False, "remember": [], "turn": 1}
    monkeypatch.setattr(agents, "watch", watch)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        gpt.hears("تمام بحول لك")
        soon(lambda: read)
        gpt.says("الله يعافيك")
        gpt.hears("وين الحساب")
        soon(lambda: len(read) == 2)
        socket.send_text("hangup")
        until(socket, "end")
    assert read[1] == "تمام بحول لك وين الحساب"


# --- What the player and the host see about it ---

def test_the_wait_is_estimated_from_the_lines(monkeypatch):
    minutes._seats.clear()
    monkeypatch.setattr(config, "LIVE_LINES", 2)
    now = time.monotonic()
    minutes._seats.update(a=minutes.Seat("p1", "n", 300, now, now - 150, True), b=minutes.Seat("p2", "n", 300, now, now - 30, True))
    assert [minutes.wait(place) for place in (1, 2, 3, 4)] == [1, 3, 4, 6]  # 30 s, 150 s, then each line again after a whole call
    minutes._seats.clear()


def test_a_player_sees_only_their_own_tokens(client, gpt):
    mine, other = ready(client), ready(client, "someone-else")
    for call_id, count in ((mine, 90), (other, 5000)):
        store.log(call_id, "watcher", "llm", 5, {"provider": "x", "model": "m", "usage": {"prompt_tokens": count, "completion_tokens": 10}})
    minutes.begin(mine)
    minutes.settle(mine, 120)
    seen = client.get("/api/usage", params={"player": PLAYER}, headers={"x-forwarded-for": "1.2.3.4"}).json()
    assert seen["tokens"] == 100 and seen["calls"] == [100] and seen["live"] == {"used": 2, "of": 10}
    assert client.get("/api/usage", params={"player": "nobody-here"}).json()["tokens"] == 0


def test_every_model_request_is_counted_with_its_cost(client):
    from app import metrics
    metrics.spent("watcher", "gpt-6-luna", {"prompt_tokens": 1_000_000, "completion_tokens": 100_000, "prompt_tokens_details": {"cached_tokens": 500_000}},
                  config.PROVIDERS["openai"]["prices"]["gpt-6-luna"])
    metrics.spent("operator", "new-model", {"prompt_tokens": 10, "completion_tokens": 5}, None)
    counts = client.get("/api/insights").json()["days"][-1]["counts"]
    assert counts["text:cost:watcher:gpt-6-luna"] == pytest.approx(0.05 + 0.005 + 0.05)
    assert counts["text:unpriced:operator:new-model"] == 15 and "text:cost:operator:new-model" not in counts
    for provider in config.PROVIDERS.values():
        if provider["model"] == json.loads((config.ROOT / "providers.json").read_text())[provider["name"]]["model"]:
            assert len(provider["prices"][provider["model"]]) == 3


def test_a_phone_to_look_around_in_needs_no_call(client):
    phone = client.post("/api/phone", json={"name": "سارة"}).json()
    assert phone["identity"]["name"] == "سارة" and phone["chats"] and not store.count_since(0)
    assert client.post("/api/phone", json={"name": "123"}).status_code == 422


def test_the_last_minute_is_announced_and_ends_with_a_goodbye(client, gpt, monkeypatch):
    force(monkeypatch, "bank_scam")
    models(monkeypatch)
    monkeypatch.setattr(config, "LIVE_MINUTES_PLAYER", 1 / 60)
    monkeypatch.setattr(config, "LIVE_SECONDS", 1)
    monkeypatch.setattr(live_call, "LAST_MINUTE", 0.6)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        assert until(socket, "low")["seconds"] <= 1
        gpt.told("لازم تقفل الحين")
        assert until(socket, "end")["why"] == "time"


def test_a_player_with_minutes_left_hears_nothing_about_them(client, gpt, monkeypatch):
    monkeypatch.setattr(config, "LIVE_SECONDS", 1)
    call_id = ready(client)
    with dial(client, call_id) as socket, pytest.raises(WebSocketDisconnect):
        until(socket, "low")


def test_an_answer_says_that_the_call_will_be_short(client, gpt, monkeypatch):
    body = {"player": PLAYER, "name": "سارة", "live": True}
    assert client.post("/api/calls", json=body).json()["short"] is None
    monkeypatch.setattr(config, "LIVE_MINUTES_PLAYER", 2)
    assert client.post("/api/calls", json=body).json()["short"] == 120


def test_an_empty_balance_is_found_out_by_one_player_only(client, gpt, monkeypatch):
    gpt.refuse = "insufficient_quota"
    call_id = ready(client)
    with dial(client, call_id) as socket:
        assert until(socket, "end")["why"] == "credit"
    reply = client.post("/api/calls", json={"player": "someone-else", "name": "سارة", "live": True})
    assert reply.status_code == 503 and reply.json()["detail"] == "live:credit"
    live_call._refused["until"] = 0
    assert client.post("/api/calls", json={"player": "someone-else", "name": "سارة", "live": True}).status_code == 200


def test_a_call_goes_on_to_its_verdict_when_the_text_models_run_dry(client, gpt, monkeypatch):
    """The voice is paid apart from them. What they did is then done by rules, and the score never needed them."""
    force(monkeypatch, "bank_scam")
    models(monkeypatch)
    call_id = ready(client)

    async def dry(*args, **kwargs):
        raise llm.LLMError("http 402")
    monkeypatch.setattr(agents, "chat", dry)
    monkeypatch.setattr(operator_agent, "chat", dry)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        gpt.up()
        agrees(gpt, call_id)
        gpt.says("بيوصلك رمز")
        gpt.delegates()
        until(socket, "inbox")
        gpt.hears("الرمز 4 8 2 1")
        soon(lambda: store.load_call(call_id)["fooled"])
        socket.send_text("hangup")
        until(socket, "end")
    result = client.post(f"/api/calls/{call_id}/end", json={"verdict": "scam"}).json()
    assert result["outcome"] == "fooled" and result["report"]["tip"] and sms(call_id) == ["code"]


# --- Money ---

def test_silence_is_counted_and_openai_has_the_last_word(client, gpt, monkeypatch):
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        time.sleep(0.5)  # Nobody says a word
        socket.send_text("hangup")
        until(socket, "end")
    soon(lambda: not minutes._seats)
    assert 0.5 <= minutes._used() < 3
    gpt.bill = 42
    call_id = ready(client, "someone-else")
    before = minutes._used()
    with dial(client, call_id) as socket:
        until(socket, "ready")
        socket.send_text("hangup")
        until(socket, "end")
    soon(lambda: not minutes._seats)
    assert minutes._used() - before == 42


def test_the_app_itself_stops_at_the_budget(client, gpt, monkeypatch):
    from app import metrics
    monkeypatch.setattr(config, "BUDGET_USD", 1.0)
    price = [1.0, 1.0, 1.0]
    metrics.spent("watcher", "m", {"prompt_tokens": 800_000}, price)  # $0.80, and $0.05 stays for the agents, so $0.15 or 3 minutes of voice
    body = {"player": PLAYER, "name": "سارة", "live": True}
    assert client.post("/api/calls", json=body).json()["short"] == 180
    metrics.spent("watcher", "m", {"prompt_tokens": 120_000}, price)
    assert client.post("/api/calls", json=body).json()["detail"] == "live:total"
    metrics.spent("watcher", "no-price", {"prompt_tokens": 100_000}, None)  # Counted as an expensive one
    monkeypatch.setattr(config, "DEMO_MODE", False)
    assert minutes.over_budget() and not llm.available()
    with pytest.raises(llm.LLMError, match="402"):
        asyncio.run(llm.chat({"id": "x"}, "watcher", []))


def test_a_call_that_holds_the_last_money_keeps_its_agents(client, gpt, monkeypatch):
    monkeypatch.setattr(config, "BUDGET_USD", 0.25)
    call_id = ready(client)
    assert minutes.begin(call_id) == pytest.approx(240)
    assert not minutes.over_budget() and minutes.spent() < 0.01
    minutes.settle(call_id, 300)
    assert minutes.over_budget()


@pytest.mark.parametrize("code", ["project_spend_limit_exceeded", "credit_balance_exhausted"])
def test_a_spend_limit_is_not_read_as_a_crowd(code):
    import httpx
    from websockets.datastructures import Headers
    from websockets.exceptions import InvalidStatus
    from websockets.http11 import Response
    body = json.dumps({"error": {"code": code}})
    assert live.refusal(InvalidStatus(Response(429, "", Headers(), body.encode()))) == "credit"
    assert live.refusal(InvalidStatus(Response(429, "", Headers(), b"{}"))) == "limit"
    assert llm._pause(httpx.Response(429, text=body)) == (300, "http 402")


# --- Changes while it runs ---

def test_the_host_raises_the_limits_without_a_restart(client, gpt, monkeypatch):
    for name in minutes.CHANGEABLE:
        monkeypatch.setattr(config, name, getattr(config, name))  # Put back after the test
    monkeypatch.setattr(config, "LIVE_MINUTES_DAY", 0)
    body = {"player": PLAYER, "name": "سارة", "live": True}
    assert client.post("/api/calls", json=body).json()["detail"] == "live:day"
    assert client.get("/api/open", params={"player": PLAYER}).json() == {"open": False}
    wanted = {"budget": 30, "day": 200, "player": 15, "bigDay": "", "bigMinutes": 300}
    assert client.post("/api/limits", json=wanted, headers={"x-forwarded-for": "1.2.3.4"}).status_code == 403
    assert client.post("/api/limits", json={**wanted, "budget": 0}).status_code == 422
    live_now = client.post("/api/limits", json=wanted).json()
    assert live_now["total"] == 560 and live_now["day"] == 200 and live_now["budget"] == 30
    assert client.get("/api/open", params={"player": PLAYER}).json() == {"open": True}
    assert client.post("/api/calls", json=body).status_code == 200
    config.LIVE_MINUTES_DAY = 50  # The server starts again with its environment
    minutes.load_limits()
    assert config.LIVE_MINUTES_DAY == 200
    assert client.get("/api/insights").json()["days"][-1]["counts"]["turned:day"] == 1


def test_slow_writing_is_not_silence(client, gpt, monkeypatch):
    monkeypatch.setattr(live_call, "SILENT", 0.3)
    monkeypatch.setattr(live_call, "PATIENT", 0.9)
    call_id = ready(client)
    with dial(client, call_id) as socket:
        until(socket, "ready")
        socket.send_text("mic:off")
        gpt.told("المايك عنده مقفل")
        for _ in range(6):
            time.sleep(0.25)
            socket.send_text("typing")
        assert not any("ساكت" in e.get("content", "") for e in gpt.seen)
        socket.send_text("mic:on")
        gpt.told("ساكت")
        socket.send_text("hangup")
        until(socket, "end")
