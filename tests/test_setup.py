"""The guided key setup and the one-command start. No network."""

import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from app import config, setup

ROOT = Path(__file__).resolve().parent.parent
NAMES = [key["name"] for key in setup.KEYS]


@pytest.fixture
def room(tmp_path, monkeypatch):
    """A folder with only the example file, and no keys in the environment."""
    (tmp_path / ".env.example").write_text((ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    monkeypatch.setattr(setup, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(os, "environ", {k: v for k, v in os.environ.items() if k not in [*NAMES, "LLM_CHAIN"]})
    monkeypatch.setattr(setup, "check_key", lambda key, value: ("ok", ""))
    monkeypatch.setattr(setup, "check_voice", lambda value: "ok")
    return tmp_path


def answer(monkeypatch, secrets, lines=("y",)):
    secrets, lines = iter(secrets), iter(lines)
    monkeypatch.setattr(setup.getpass, "getpass", lambda prompt: next(secrets))
    monkeypatch.setattr("builtins.input", lambda prompt="": next(lines))


def env(room):
    return setup.dotenv_values(room / ".env")


def test_every_provider_is_offered():
    assert {(k["provider"], k["name"]) for k in [*setup.KEYS, setup.LIVE_KEY]} == \
           {(name, item["key_env"]) for name, item in config.PROVIDERS.items()}


def test_first_run_saves_keys_without_showing_them(room, monkeypatch, capsys):
    answer(monkeypatch, [' "gemini-secret-1234"\n', "groq-secret-5678", "", ""])
    assert setup.run()
    assert env(room)["GEMINI_API_KEY"] == "gemini-secret-1234"
    assert env(room)["GROQ_API_KEY"] == "groq-secret-5678"
    assert env(room)["LLM_CHAIN"] == "gemini,groq"
    assert env(room)["TEMPERATURE"] == "0.85"
    shown = capsys.readouterr().out
    assert "gemini-secret" not in shown and "groq-secret" not in shown


def test_pressing_enter_keeps_everything_already_saved(room, monkeypatch):
    before = "LLM_CHAIN=gemini,openrouter\nGEMINI_API_KEY=old-gemini-key\nSCAM_SHARE=0.4\n"
    (room / ".env").write_text(before, encoding="utf-8")
    answer(monkeypatch, ["", "", "", ""])
    assert setup.run()
    after = env(room)
    assert (after["GEMINI_API_KEY"], after["LLM_CHAIN"], after["SCAM_SHARE"]) == \
           ("old-gemini-key", "gemini,openrouter", "0.4")


def test_a_model_outside_the_saved_order_can_still_run(room, monkeypatch):
    (room / ".env").write_text("LLM_CHAIN=gemini,openrouter\n", encoding="utf-8")
    answer(monkeypatch, ["", "groq-secret-5678", "", ""])
    setup.run()
    assert env(room)["LLM_CHAIN"] == "groq"


def test_no_keys_writes_nothing(room, monkeypatch):
    answer(monkeypatch, ["", "", "", ""])
    assert not setup.run()
    assert not (room / ".env").exists()


def test_declining_to_save_keeps_keys_for_this_run_only(room, monkeypatch):
    answer(monkeypatch, ["gemini-secret-1234", "", "", ""], ["n"])
    assert setup.run()
    assert not (room / ".env").exists()
    assert os.environ["GEMINI_API_KEY"] == "gemini-secret-1234"


def test_a_refused_key_is_asked_again(room, monkeypatch):
    monkeypatch.setattr(setup, "check_key", lambda key, value: ("wrong", "401") if value == "typo" else ("ok", ""))
    answer(monkeypatch, ["typo", "gemini-secret-1234", "", "", ""])
    setup.run()
    assert env(room)["GEMINI_API_KEY"] == "gemini-secret-1234"


def test_voice_terms_are_explained_then_tried_again(room, monkeypatch, capsys):
    results = iter(["terms", "ok"])
    monkeypatch.setattr(setup, "check_voice", lambda value: next(results))
    answer(monkeypatch, ["", "groq-secret-5678", "", ""], ["", "y"])
    setup.run()
    assert setup.VOICE_TERMS in capsys.readouterr().out


@pytest.mark.parametrize("status,expected", [(200, "ok"), (401, "wrong"), (400, "wrong"), (429, "unknown"), (503, "unknown")])
def test_check_reads_the_answer(monkeypatch, status, expected):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(status))
    assert setup.check_key(setup.KEYS[0], "x")[0] == expected


def test_check_survives_no_internet(monkeypatch):
    def down(*args, **kwargs):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(httpx, "get", down)
    monkeypatch.setattr(httpx, "post", down)
    assert setup.check_key(setup.KEYS[0], "x") == ("unknown", "ConnectError")
    assert setup.check_voice("x") == "unknown"


def test_the_reason_never_repeats_the_key(monkeypatch):
    refused = '{"error": {"message": "Incorrect API key: gemini-secret-1234"}}'
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(401, text=refused))
    assert setup.check_key(setup.KEYS[0], "gemini-secret-1234") == ("wrong", "401 Incorrect API key: [key]")


@pytest.mark.parametrize("pasted", ["sk-abcdefghijklmnopqrst", " 'sk-abcdefghijklmnopqrst'\r\n", "\u200fsk-abcdefghijklmnopqrst",
                                    "GEMINI_API_KEY=sk-abcdefghijklmnopqrst", "sk-abcdefghijklmnopqrst" * 2,
                                    "\x1b[200~sk-abcdefghijklmnopqrst\x1b[201~"])
def test_a_pasted_key_is_cleaned(pasted):
    assert setup._clean(pasted) == "sk-abcdefghijklmnopqrst"


def test_typing_shows_stars_only(capsys):
    assert setup._type_masked("key: ", iter_keys("abx\x7fc\r")) == "abc"
    assert capsys.readouterr().out == "key: ***\b \b*\n"


def iter_keys(text):
    yield from text


def test_start_explains_itself():
    result = subprocess.run([sys.executable, "start.py", "--help"], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0 and "--demo" in result.stdout


FAKE = """import sys, time
print("INF Requesting new quick Tunnel on trycloudflare.com...")
print({line!r}, flush=True)
{after}
"""


@pytest.mark.parametrize("line,after,expected", [
    ("INF |  https://calm-red-fox.trycloudflare.com  |", "print('INF Registered tunnel connection connIndex=0', flush=True)", "https://calm-red-fox.trycloudflare.com"),
    ('failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel": dial tcp', "sys.exit(1)", "did not open")])
def test_phone_link_is_shown_or_explained(tmp_path, monkeypatch, capfd, line, after, expected):
    import time

    from app import tunnel
    script = tmp_path / "fake.py"
    script.write_text(FAKE.format(line=line, after=after), encoding="utf-8")
    popen = subprocess.Popen
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda command, **options: popen([sys.executable, str(script)], **options))
    tunnel.start("cloudflared", 8000).wait(10)
    shown = ""
    for _ in range(50):
        time.sleep(0.05)
        shown += capfd.readouterr().out
        if expected in shown:
            break
    assert expected in shown


def test_missing_cloudflared_says_how_to_get_it(monkeypatch):
    from app import tunnel
    monkeypatch.setattr(tunnel, "find", lambda: None)
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="winget install"):
        tunnel.ensure()


@pytest.mark.parametrize("text,found", [("https://a-b1.trycloudflare.com", True), ("https://api.trycloudflare.com/tunnel", False)])
def test_only_the_public_link_counts(text, found):
    from app import tunnel
    assert bool(tunnel.URL_RE.search(text)) == found
