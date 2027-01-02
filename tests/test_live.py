"""The live call against a stand-in for OpenAI, so nothing here costs money."""
import asyncio
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.sync.server import serve

from app import audition, config, live, minutes, scenarios, setup, voices
from app.main import app
from tests.test_app import isolated  # noqa: F401

HOME = {"origin": "http://testserver"}


@pytest.fixture
def openai(monkeypatch):
    """Plays one greeting, repeats what it hears, and keeps what it was sent."""
    got = []

    def answer(line):
        got.append(line.request.headers["Authorization"])
        for raw in line:
            event = json.loads(raw)
            got.append(event)
            say = lambda **item: line.send(json.dumps(item))
            if event["type"] == "session.start":
                if got[0].endswith("empty"):
                    say(type="error", error={"code": "credit_balance_exhausted"})
                    continue
                say(type="session.started")
                say(type="session.output_transcript.delta", delta="بيوصلك ")
                say(type="session.output_transcript.delta", delta="رمز الحين")
            elif event["type"] == "session.input_audio.append":
                say(type="session.output_audio.delta", delta=event["audio"])
                say(type="session.delegation.created", delegation_id="d1")
            elif event["type"] == "session.close":
                say(type="session.closed", reason="close_requested")
                return

    server = serve(answer, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(config, "LIVE_URL", f"ws://127.0.0.1:{server.socket.getsockname()[1]}")
    monkeypatch.setattr(config, "OPENAI_API_KEY", "sk-test")
    yield got
    server.shutdown()


def open_call(headers=HOME, query="story=bank_scam&name=سارة"):
    return TestClient(app).websocket_connect(f"/api/live?{query}", headers=headers)


def until(socket, kind):
    while (message := socket.receive_json())["type"] != kind:
        pass
    return message


def test_voice_goes_both_ways_and_the_bill_is_shown(openai):
    with open_call() as socket:
        assert until(socket, "ready")["limit"] == config.LIVE_SECONDS
        assert "رمز" in until(socket, "sms")["text"]
        socket.send_bytes(b"\x01\x02" * 960)
        assert socket.receive_bytes() == b"\x01\x02" * 960
        limit = time.time() + 3
        while openai[-1]["type"] != "session.instructions.append" and time.time() < limit:
            time.sleep(0.01)  # The request is answered a moment after the sound
        socket.send_text("hangup")
        end = until(socket, "end")
    assert end["why"] == "hangup" and end["legit"] is False and end["cost"] < 0.01
    start = openai[1]["session"]
    assert openai[0] == "Bearer sk-test" and start["model"] == "gpt-live-1.2"
    assert "سارة" in start["input"][0]["content"][0]["text"] and start["audio"]["format"]["rate"] == live.RATE
    assert base64.b64decode(openai[2]["audio"]) == b"\x01\x02" * 960
    assert any(e["type"] == "session.instructions.append" and e["delegation_id"] == "d1" for e in openai[2:])


def test_a_call_ends_by_itself(openai, monkeypatch):
    monkeypatch.setattr(config, "LIVE_SECONDS", 0.3)
    with open_call() as socket:
        assert until(socket, "end")["why"] == "time"


def test_an_empty_balance_is_explained(openai, monkeypatch):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "empty")
    with open_call() as socket:
        assert until(socket, "error")["reason"] == "credit"


@pytest.mark.parametrize("headers", [
    {"origin": "https://elsewhere.example"}, {}, HOME | {"x-forwarded-for": "203.0.113.9"}])
def test_nobody_else_can_spend_the_credit(openai, headers):
    with open_call(headers) as socket, pytest.raises(WebSocketDisconnect) as closed:
        socket.receive_json()
    assert closed.value.code == 4403 and not openai


def test_every_story_has_live_instructions():
    for card_id in scenarios.load_all():
        card = scenarios.cast(card_id, "سارة")
        text = live.instructions(card, "سارة")
        assert "{" not in text and len(text) < 8000
        assert not card.get("code") or card["code"] not in text


def test_the_trial_spends_from_the_same_budget(openai, monkeypatch):
    before = minutes._used()
    with open_call() as socket:
        until(socket, "ready")
        socket.send_text("hangup")
        until(socket, "end")
    assert 0 < minutes._used() - before < 5
    monkeypatch.setattr(config, "BUDGET_USD", 0.06)
    count = len(openai)
    with open_call() as socket:
        assert until(socket, "error")["reason"] == "credit"
    assert len(openai) == count  # OpenAI was not even called


def test_callers_have_their_own_manner():
    casts = [scenarios.cast("sale_scam", "سارة") for _ in range(40)]
    assert len({card["manner"] for card in casts}) > 4
    assert all(card["manner"] in live.instructions(card, "سارة") for card in casts)
    # The courier's broken Arabic is already a manner of its own
    courier = scenarios.cast("delivery_real", "سارة")
    assert not courier["manner"] and "كيرلا" in live.instructions(courier, "سارة") and live.voice_for(courier) == "cedar"


def test_one_command_starts_the_whole_game(monkeypatch):
    asked = []
    monkeypatch.setattr(setup, "run_live", lambda: asked.append(1))
    monkeypatch.setattr(setup.os, "environ", env := {})
    setup.run_game()
    assert asked and env["LIVE_CALLS"] == "1" and env["LLM_CHAIN"] == "openai" and float(env["BUDGET_USD"]) == 5


def test_voices_are_made_once_and_used(monkeypatch, tmp_path):
    asked = []

    class Answers(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append(body)
            known = "saudi-7" not in body["name"]
            self.send_response(200 if known else 400)
            self.end_headers()
            self.wfile.write(json.dumps({"id": f"voice_{len(asked)}"} if known else {"error": "no"}).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(config, "VOICES_URL", f"http://127.0.0.1:{server.server_port}/v1/audio/voices")
    monkeypatch.setattr(config, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "voices.db")
    monkeypatch.setattr(voices, "_made", {})
    courier = scenarios.cast("delivery_real", "سارة")
    assert live.voice_for(courier) == "cedar"
    asyncio.run(voices.make())
    assert live.voice_for(courier) == "rafiq-2" and len(asked) == len(voices.DESIGNS) + 1
    assert all(body["type"] == "prompt" and len(body.get("script_hint", "")) <= 2000 for body in asked)
    start = live.start_message(courier, "سارة", "rafiq-2")
    assert start["session"]["audio"]["output"]["voice"] == {"id": "voice_1"}
    assert live.start_message(courier, "سارة", "cedar")["session"]["audio"]["output"]["voice"] == "cedar"
    voices._made.clear()  # A restart reads them back, and only the one that failed is asked for again
    asyncio.run(voices.make())
    assert voices.made("rafiq-2") and not voices.made("saudi-7") and len(asked) == len(voices.DESIGNS) + 3 and "400" in voices.why_missing("saudi-7")
    server.shutdown()


def test_a_voice_gets_a_caller_of_its_own_gender():
    for _ in range(20):
        assert scenarios.cast("telecom_late", "سارة", "male")["gender"] == "male"
        assert scenarios.cast("telecom_late", "سارة", "female")["gender"] == "female"


def test_callers_only_get_the_voices_that_were_kept(monkeypatch):
    men, women = voices.for_callers(False), voices.for_callers(True)
    assert len(men) == 9 and len(women) == 9 and "stone" in men and not {"meridian", "willow", "saudi-4", "saudi-7"} & {*men, *women}
    monkeypatch.setattr(voices, "_made", dict.fromkeys(voices.DESIGNS, "voice_1"))
    assert voices.for_callers(False) == ["saudi-4", *men] and voices.for_callers(True) == ["saudi-7", *women]


def test_every_voice_can_be_heard_once_and_replayed_for_free(openai, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "samples.db")
    monkeypatch.setattr(audition, "QUIET", 0.3)
    monkeypatch.setattr(audition, "_loud", lambda sound: len(openai) < 8)
    client = TestClient(app)
    listed = client.get("/api/voices").json()["voices"]
    assert {"yaz", "saudi-4"} <= {v["name"] for v in listed} and not {"nader", "yomna"} & {v["name"] for v in listed}
    first = client.get("/api/voices/yaz")
    assert first.status_code == 200 and first.content[:4] == b"RIFF"
    asked = len(openai)
    assert client.get("/api/voices/yaz").content == first.content and len(openai) == asked
    assert openai[1]["session"]["audio"]["output"]["voice"] == "yaz"
    monkeypatch.setattr(live, "make_again", lambda: None)
    assert client.get("/api/voices/saudi-4").json()["detail"] == "voice"
    assert client.get("/api/voices/nobody").status_code == 404
    assert client.get("/api/voices/yaz", headers={"sec-fetch-site": "cross-site"}).status_code == 403
