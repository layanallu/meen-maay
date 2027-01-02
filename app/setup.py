"""Asks for API keys in the terminal, checks each one, and saves them to .env.

    python -m app.setup

The checks list models or read the key's own details, so they use no tokens. The one exception is the Saudi voice,
which speaks a single word to see whether its terms were accepted.
"""

import getpass
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
VOICE_MODEL = "canopylabs/orpheus-arabic-saudi"
VOICE_TERMS = "https://console.groq.com/playground?model=canopylabs%2Forpheus-arabic-saudi"

# In the order the app tries them. Only the first two are worth setting up for most people.
KEYS = [
    {"name": "GEMINI_API_KEY", "provider": "gemini", "title": "Google Gemini", "cost": "free, no card",
     "use": "Runs the agents. Without it, or another model below, callers only read written lines.",
     "page": "https://aistudio.google.com/app/apikey",
     "check": "https://generativelanguage.googleapis.com/v1beta/openai/models"},
    {"name": "GROQ_API_KEY", "provider": "groq", "title": "Groq", "cost": "free, no card",
     "use": "Gives callers a Saudi voice and understands what you say. It can also back up Gemini.",
     "page": "https://console.groq.com/keys",
     "check": "https://api.groq.com/openai/v1/models"},
    {"name": "OPENROUTER_API_KEY", "provider": "openrouter", "title": "OpenRouter", "cost": "optional, paid",
     "use": "Takes over when Gemini is slow or out of quota.",
     "page": "https://openrouter.ai/settings/keys",
     "check": "https://openrouter.ai/api/v1/key"},
    {"name": "ANTHROPIC_API_KEY", "provider": "claude", "title": "Claude", "cost": "optional, paid",
     "use": "Another backup model.",
     "page": "https://platform.claude.com/keys/api-keys",
     "check": "https://api.anthropic.com/v1/models"},
]


LIVE_KEY = {"name": "OPENAI_API_KEY", "provider": "openai", "title": "OpenAI", "cost": "paid, from $5",
            "use": "Runs the live call trial, about $0.05 a minute.",
            "page": "https://platform.openai.com/api-keys", "check": "https://api.openai.com/v1/models"}


def saved() -> dict[str, str]:
    """Keys from .env and from the environment, which wins as it does in the app."""
    values = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    return {k["name"]: (os.getenv(k["name"]) or values.get(k["name"]) or "").strip() for k in KEYS}


def check_key(key: dict, value: str) -> tuple[str, str]:
    """Return "ok", "wrong" or "unknown" when the service gave no clear answer, and the reason it gave."""
    headers = {"x-api-key": value, "anthropic-version": "2023-06-01"} if key["provider"] == "claude" \
        else {"Authorization": f"Bearer {value}"}
    try:
        reply = httpx.get(key["check"], headers=headers, timeout=12)
    except (httpx.HTTPError, ValueError) as exc:
        return "unknown", type(exc).__name__
    if reply.status_code == 200:
        return "ok", ""
    return "wrong" if reply.status_code in {400, 401, 403} else "unknown", _reason(reply, value)


def _reason(reply: httpx.Response, value: str) -> str:
    """The service's own words, without the key in case it repeats it."""
    found = re.search(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)"', reply.text)
    text = found[1].replace(value, "[key]") if found else ""
    return f"{reply.status_code} {text[:160]}".strip()


def check_voice(value: str) -> str:
    """Return "ok", "terms" when the model's terms are not accepted yet, or "unknown"."""
    try:
        reply = httpx.post("https://api.groq.com/openai/v1/audio/speech", timeout=20,
                           headers={"Authorization": f"Bearer {value}"},
                           json={"model": VOICE_MODEL, "voice": "fahad", "input": "ألو", "response_format": "wav"})
    except httpx.HTTPError:
        return "unknown"
    return "ok" if reply.status_code == 200 else "terms" if "terms" in reply.text else "unknown"


def _hint(value: str) -> str:
    return f"ends with {value[-4:]}" if len(value) >= 12 else "set"


def _clean(raw: str) -> str:
    """Keep only the key, however it was copied."""
    text = re.sub(r"\x1b\[20[01]~", "", raw)  # Marks some terminals put around pasted text
    text = re.sub(r"[^\x21-\x7e]|[\"'`]", "", text)  # Spaces, line breaks, quotes and hidden direction marks
    text = re.sub(r"^(?:export)?[A-Z_]+=", "", text)  # A whole line copied from .env
    twice = re.fullmatch(r"(.{20,}?)\1+", text)  # Pasted more than once, because nothing seemed to happen
    return twice[1] if twice else text


def _windows_keys():
    import msvcrt
    while True:
        char = msvcrt.getwch()
        if char in "\x00\xe0":  # Arrows and function keys come in two parts
            msvcrt.getwch()
        elif char == "\x16":  # This window passes Ctrl+V on instead of pasting
            pasted = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                                    capture_output=True, text=True).stdout
            yield from pasted.strip()
        elif char in "\r\n" and msvcrt.kbhit():
            continue  # A line break inside pasted text
        else:
            yield char


def _unix_keys():
    import select
    import termios
    import tty
    screen = sys.stdin.fileno()
    before = termios.tcgetattr(screen)
    try:
        tty.setcbreak(screen)
        while True:
            char = os.read(screen, 1).decode("utf-8", "ignore")
            if char in {"\r", "\n"} and select.select([screen], [], [], 0)[0]:
                continue
            yield char
    finally:
        termios.tcsetattr(screen, termios.TCSADRAIN, before)


def _type_masked(prompt: str, keys) -> str:
    """Read a line and show a star for every character."""
    print(prompt, end="", flush=True)
    typed = ""
    for char in keys:
        if char in {"\r", "\n"}:
            break
        if char == "\x03":
            raise KeyboardInterrupt
        if char == "\x04":
            raise EOFError
        if char in {"\b", "\x7f"}:
            if typed:
                typed = typed[:-1]
                print("\b \b", end="", flush=True)
            continue
        typed += char
        print("*", end="", flush=True)
    keys.close()
    print()
    return typed


def _read_secret(prompt: str) -> str:
    if not sys.stdin.isatty():
        return _clean(getpass.getpass(prompt))
    return _clean(_type_masked(prompt, _windows_keys() if os.name == "nt" else _unix_keys()))


def _ask_yes(question: str) -> bool:
    return input(f"{question} [Y/n] ").strip().lower() not in {"n", "no"}


def _ask_key(key: dict, current: str) -> str:
    print(f"\n{key['title']}  ({key['cost']})")
    print(f"    {key['use']}")
    print(f"    Get a key: {key['page']}")
    keep = f"Enter keeps the current key, which {_hint(current)}" if current else "Enter skips it"
    while True:
        value = _read_secret(f"    Paste the key once, it shows as stars. {keep}: ")
        if not value:
            return current
        print(f"    Received {len(value)} characters. Checking...", end=" ", flush=True)
        result, reason = check_key(key, value)
        if result == "ok":
            print("it works.")
            return value
        if result == "unknown":
            print(f"no clear answer ({reason}), so the key is kept unchecked.")
            return value
        print("the service refused this key.")
        print(f"    Reason: {reason}")
        print("    Copy it again with the copy button on the page, or press Enter to skip.")


def _accept_voice_terms(value: str) -> None:
    while True:
        print("    Trying the Saudi voice...", end=" ", flush=True)
        result = check_voice(value)
        if result == "ok":
            print("it speaks.")
            return
        if result == "unknown":
            print("no answer. Run python -m app.check voice later to test it.")
            return
        print("one step is missing.")
        print("    This voice needs its terms accepted once per account:")
        print(f"      1. Open {VOICE_TERMS}")
        print("      2. Sign in, accept the terms, and come back here.")
        if input("    Press Enter to try again, or type s to skip: ").strip().lower() == "s":
            print("    Skipped. In Edge, the browser's own Arabic voice is used until then.")
            return


def write_env(values: dict[str, str]) -> None:
    """Fill the keys into .env and leave every other setting as it was."""
    source = ENV_FILE if ENV_FILE.exists() else ROOT / ".env.example"
    text = source.read_text(encoding="utf-8")
    for name, value in values.items():
        line = f"{name}={value}"
        text, found = re.subn(rf"(?m)^{name}=.*$", lambda _: line, text)
        if not found:
            text = f"{text.rstrip()}\n{line}\n"
    ENV_FILE.write_text(text, encoding="utf-8")
    if os.name != "nt":
        ENV_FILE.chmod(0o600)


def _chain(chosen: dict[str, str]) -> str:
    """The order of models to save, or nothing when the order already in .env can run."""
    ready = [k["provider"] for k in KEYS if chosen[k["name"]]]
    if ENV_FILE.exists():
        wanted = (dotenv_values(ENV_FILE).get("LLM_CHAIN") or "gemini,openrouter").split(",")
        if any(name.strip().lower() in ready for name in wanted):
            return ""
    return ",".join(ready)


def run() -> bool:
    """The whole conversation. Returns whether any model is ready."""
    current = saved()
    print("\nMeen Maay setup")
    print("Your keys stay on this computer. Nothing you paste is shown or logged.")
    print("Step by step, with links: docs/API_KEYS.md")
    chosen = {}
    for key in KEYS:
        chosen[key["name"]] = _ask_key(key, current[key["name"]])
        if key["provider"] == "groq" and chosen[key["name"]] and chosen[key["name"]] != current[key["name"]]:
            _accept_voice_terms(chosen[key["name"]])
    if not any(chosen.values()):
        print("\nNo key was entered, so nothing was saved.")
        return False
    chain = _chain(chosen)
    if chain:
        chosen["LLM_CHAIN"] = chain
    if _ask_yes("\nSave the keys in .env for next time? Git ignores that file."):
        write_env(chosen)
        print("Saved.")
    else:
        print("Not saved. The keys work until this program closes.")
    os.environ.update({name: value for name, value in chosen.items() if value})
    return True


def run_live() -> None:
    """Ask for the live call's key once."""
    current = (os.getenv(LIVE_KEY["name"]) or (dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}).get(LIVE_KEY["name"]) or "").strip()
    if not current and (value := _ask_key(LIVE_KEY, "")):
        write_env({LIVE_KEY["name"]: value})
        os.environ[LIVE_KEY["name"]] = value


def run_game() -> None:
    """The whole game with live calls, every agent on the same OpenAI key. For one tester, so the day is long and the budget small."""
    run_live()
    for name, value in {"LIVE_CALLS": "1", "LLM_CHAIN": "openai", "BUDGET_USD": "5", "LIVE_MINUTES_PLAYER": "50",
                        "LIVE_MINUTES_NETWORK": "50"}.items():
        os.environ[name] = value


if __name__ == "__main__":
    try:
        run()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Nothing was saved.")
