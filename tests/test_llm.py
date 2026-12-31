"""Provider switching and failover against a fake transport. No network."""

import asyncio
import time

import httpx
import pytest

from app import config, llm, store

OK = {"choices": [{"message": {"content": "هلا"}}], "usage": {}}


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "calls.db")
    monkeypatch.setattr(config, "LLM_CHAIN", ["gemini", "openrouter"])
    for name in config.PROVIDERS:
        monkeypatch.setitem(config.PROVIDERS, name, {**config.PROVIDERS[name], "key": f"secret-{name}"})
    llm._recent.clear()
    llm._paused.clear()
    llm._speed.clear()


@pytest.fixture
def server(monkeypatch):
    """Fake endpoint: map a provider name to an HTTP status."""
    status, seen = {}, []

    async def fake_post(provider, payload):
        slot = provider["slot"]
        seen.append((slot, payload))
        code = status.get(slot, 200)
        if code == "slow":
            await asyncio.sleep(5)
            code = 200
        request = httpx.Request("POST", provider["url"])
        if code != 200:
            raise httpx.HTTPStatusError("x", request=request, response=httpx.Response(code, request=request))
        return OK

    monkeypatch.setattr(llm, "_post", fake_post)
    return status, seen


def ask(provider=None, **kwargs):
    state = {"id": "c1", "provider": provider}
    return asyncio.run(llm.chat(state, "caller", [{"role": "user", "content": "ألو"}], **kwargs))


def test_first_in_chain_answers(server):
    assert ask() == "هلا"
    assert [n for n, _ in server[1]] == ["gemini"]


def test_player_choice_overrides_order(server):
    ask("openrouter")
    assert server[1][0][0] == "openrouter"


@pytest.mark.parametrize("code", [404, 429, 500])
def test_failover_to_backup_model(server, code, monkeypatch):
    monkeypatch.setattr(config, "LLM_CHAIN", ["gemini"])
    server[0]["gemini"] = code
    assert ask() == "هلا"
    assert [n for n, _ in server[1]] == ["gemini", "gemini/backup"]
    assert server[1][1][1]["model"] == "gemini-3.5-flash-lite"


def test_bad_key_skips_the_backup_model(server):
    server[0]["gemini"] = 401
    assert ask() == "هلا"
    assert [n for n, _ in server[1]] == ["gemini", "openrouter"]


def test_slow_caller_reply_races_the_next_model(server, monkeypatch):
    monkeypatch.setattr(config, "HEDGE_AFTER", 0.05)
    server[0]["gemini"] = "slow"
    started = time.perf_counter()
    assert ask() == "هلا"
    assert time.perf_counter() - started < 2
    assert [n for n, _ in server[1]] == ["gemini", "openrouter"]


def test_limit_stops_waiting(server):
    server[0].update({"gemini": "slow"})
    started = time.perf_counter()
    with pytest.raises(llm.LLMError, match="late"):
        ask(limit=0.1)
    assert time.perf_counter() - started < 1


def test_fast_reply_uses_one_request(server):
    ask()
    assert len(server[1]) == 1


def test_exhausted_provider_is_skipped_next_time(server):
    server[0]["gemini"] = 429
    ask()
    ask()
    assert [n for n, _ in server[1]] == ["gemini", "openrouter", "openrouter"]


def test_all_down_raises(server):
    server[0].update({"gemini": 500, "gemini/backup": 500, "openrouter": 500})
    with pytest.raises(llm.LLMError):
        ask()


def test_background_work_leaves_quota_for_caller(server, monkeypatch):
    monkeypatch.setattr(config, "LLM_CHAIN", ["gemini"])
    for _ in range(6):
        ask()
    with pytest.raises(llm.LLMError):
        ask(background=True)
    assert ask() == "هلا"


def test_claude_payload_has_no_temperature():
    messages = [{"role": "user", "content": "ألو"}]
    assert "temperature" not in llm._payload(config.PROVIDERS["claude"], messages, 100, 0.7)
    assert "temperature" in llm._payload(config.PROVIDERS["gemini"], messages, 100, 0.7)


def test_keys_never_reach_logs(server):
    server[0]["gemini"] = 401
    ask()
    assert "secret-" not in str(store.events("c1"))


def test_a_model_that_keeps_stalling_loses_first_place(server, monkeypatch):
    monkeypatch.setattr(config, "HEDGE_AFTER", 0.05)
    server[0]["gemini"] = "slow"
    ask()
    server[1].clear()
    started = time.perf_counter()
    assert ask() == "هلا"
    assert time.perf_counter() - started < 0.04 and server[1][0][0] == "openrouter"
