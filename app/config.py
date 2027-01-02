"""Runtime configuration, read once from the environment."""

import json
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _load_providers() -> dict[str, dict]:
    """Merge the provider catalogue with keys and model overrides from the environment."""
    catalogue = json.loads((ROOT / "providers.json").read_text(encoding="utf-8"))
    return {
        name: {**item, "name": name,
               "key": os.getenv(item["key_env"], "").strip(),
               **({"rpm": int(rpm)} if (rpm := os.getenv(f"{name.upper()}_RPM", "").strip()) else {}),
               "model": os.getenv(f"{name.upper()}_MODEL", "").strip() or item["model"]}
        for name, item in catalogue.items()
    }


def _load_chain(providers: dict[str, dict]) -> list[str]:
    """First usable name answers; the rest take over when it fails."""
    wanted = [n.strip().lower() for n in os.getenv("LLM_CHAIN", "gemini,openrouter").split(",") if n.strip()]
    unknown = [n for n in wanted if n not in providers]
    if unknown:
        raise ValueError(f"LLM_CHAIN has unknown providers: {', '.join(unknown)}. "
                         f"Available: {', '.join(providers)}")
    return [n for n in wanted if providers[n]["key"]]


PROVIDERS = _load_providers()
LLM_CHAIN = _load_chain(PROVIDERS)
TEMPERATURE = float(os.getenv("TEMPERATURE", "0.85"))
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "8"))
WATCH_LIMIT = 6.0  # The watcher works beside the caller, so this never delays a reply
SCAM_SHARE = float(os.getenv("SCAM_SHARE", "0.65"))  # How often the caller is a scammer
# A caller reply slower than this starts the next model in parallel. First answer wins.
HEDGE_AFTER = float(os.getenv("HEDGE_AFTER", "1.8"))

# Demo mode runs scripted lines so the UI works without a key or cost.
DEMO_ASKED = os.getenv("DEMO_MODE", "").lower() in {"1", "true", "yes"}
DEMO_MODE = DEMO_ASKED or not LLM_CHAIN  # The trial page needs no text model, so an OpenAI key alone ends up here

DB_PATH = Path(os.getenv("DB_PATH", ROOT / "data" / "calls.db"))
LOGS_DIR = Path(os.getenv("LOGS_DIR", ROOT / "logs"))
SCENARIOS_DIR = ROOT / "scenarios"
STATIC_DIR = ROOT / "static"

# Limits for players who arrive through a link. The computer running the server is never limited.
CALLS_PER_HOUR = int(os.getenv("CALLS_PER_HOUR", "40"))
REQUESTS_PER_MINUTE = int(os.getenv("REQUESTS_PER_MINUTE", "400"))
# Limits for everyone together, counted from midnight. They protect the quota and the bill. 0 means no limit.
CALLS_PER_DAY = int(os.getenv("CALLS_PER_DAY", "0"))
VOICED_CALLS_PER_DAY = int(os.getenv("VOICED_CALLS_PER_DAY", "0"))  # Calls with the cloud voice
# The header in which the nearest proxy reports the visitor's address. Name only one that visitors cannot set themselves.
CLIENT_IP_HEADER = os.getenv("CLIENT_IP_HEADER", "x-forwarded-for").strip().lower()
# Opens the dashboard from another machine, at /dashboard.html#key. Empty keeps it on the server's own machine.
ADMIN_KEY = os.getenv("ADMIN_KEY", "").strip()
# Shown on the privacy page, so players can reach whoever runs the server
CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "").strip()
# Calls, logs and voice files older than this are deleted at startup and every few hours. 0 keeps everything.
KEEP_DAYS = int(os.getenv("KEEP_DAYS", "0"))

# The live call, where the caller hears and talks at the same time. OpenAI bills it by the second.
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
LIVE_MODEL = os.getenv("LIVE_MODEL", "gpt-live-1.2").strip()
VOICES_URL = os.getenv("VOICES_URL", "https://api.openai.com/v1/audio/voices").strip()
LIVE_URL = os.getenv("LIVE_URL", "wss://api.openai.com/v1/live/sessions").strip()
# 1 gives players live calls. 0 keeps the earlier way: speech to text, a text model, then a voice.
LIVE_CALLS = os.getenv("LIVE_CALLS", "0").strip() == "1"
LIVE_SECONDS = int(os.getenv("LIVE_SECONDS", "300"))  # The caller wraps up a minute earlier, so this cut is rarely reached
LIVE_LINES = int(os.getenv("LIVE_LINES", "5"))  # Calls at the same moment. Others wait in a queue
# Minutes of live calls. The total covers the whole prepaid credit and never resets, so raise it after adding credit.
LIVE_MINUTES_TOTAL = float(os.getenv("LIVE_MINUTES_TOTAL", "400"))
# US dollars for the voice and every text model together, since the beginning. At this amount the app itself stops asking. 0 is no limit.
BUDGET_USD = float(os.getenv("BUDGET_USD", "22" if LIVE_CALLS else "0"))
LIVE_MINUTES_DAY = float(os.getenv("LIVE_MINUTES_DAY", "50"))
LIVE_BIG_DAY = os.getenv("LIVE_BIG_DAY", "").strip()  # A date such as 2027-01-20, when more people are expected
LIVE_MINUTES_BIG_DAY = float(os.getenv("LIVE_MINUTES_BIG_DAY", "100"))
LIVE_MINUTES_PLAYER = float(os.getenv("LIVE_MINUTES_PLAYER", "10"))  # A day, for one browser
LIVE_MINUTES_NETWORK = float(os.getenv("LIVE_MINUTES_NETWORK", "20"))  # A day, for one address, which a family or a mobile network shares

MAX_TURNS = 22
MAX_TEXT = 400
MAX_REVIEWS = 2
