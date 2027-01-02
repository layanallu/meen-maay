"""The live call against a stand-in for OpenAI, so nothing here costs money."""
import base64
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.sync.server import serve

from app import config, live, minutes, scenarios, setup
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
