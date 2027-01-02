"""Numbers behind the monitoring page, computed from the event log."""

import json
import time
from collections import Counter, defaultdict

from . import config, store


UNKNOWN = 4.0  # Dollars for a million tokens, when the price is not in providers.json


def _percentile(values: list[int], share: float) -> int:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))] if ordered else 0


def summary() -> dict:
    with store._db() as db:
        rows = db.execute("SELECT agent, kind, ms, detail FROM events").fetchall()
        calls = db.execute("SELECT scenario, legit, outcome FROM calls WHERE status='done'").fetchall()
    speed, tokens, models = defaultdict(list), defaultdict(lambda: [0, 0, 0]), Counter()
    errors, blocks, tools, ratings = Counter(), Counter(), Counter(), Counter()
    for row in rows:
        detail, agent, kind = json.loads(row["detail"]), row["agent"], row["kind"]
        if kind == "llm":
            usage = detail.get("usage") or {}
            speed[agent].append(row["ms"])
            tokens[agent][0] += 1
            tokens[agent][1] += usage.get("prompt_tokens") or 0
            tokens[agent][2] += usage.get("completion_tokens") or 0
            models[detail["model"]] += 1
        elif kind in {"tts", "stt"}:
            speed[kind].append(row["ms"])
        elif kind == "wait":
            speed["wait"].append(row["ms"])
        elif kind == "error":
            errors[f"{detail.get('model') or detail.get('provider')}: {detail['error']}"] += 1
        elif kind == "tool":
            tools[detail["tool"]] += 1
        elif kind == "rating":
            ratings[detail["value"]] += 1
        elif agent == "guard":
            blocks[detail.get("rule") or kind] += 1
    scams = [c for c in calls if not c["legit"]]
    return {
        "calls": len(calls), "scams": len(scams), "fooled": sum(c["outcome"] == "fooled" for c in scams),
        "ratings": ratings, "models": models.most_common(), "errors": errors.most_common(8), "tools": tools.most_common(),
        "blocks": blocks.most_common(8),
        "speed": {k: {"median": _percentile(v, 0.5), "p95": _percentile(v, 0.95), "count": len(v)} for k, v in speed.items()},
        "tokens": {k: {"requests": v[0], "input": v[1], "output": v[2]} for k, v in tokens.items()},
    }


def spent(agent: str, model: str, usage: dict, price: list[float] | None) -> None:
    """The tokens of one request and what they cost at the list price. price: dollars for a million tokens in, in from the cache, and out."""
    read, wrote = usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0
    cached = min(read, (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    counts = {"requests": 1, "in": read, "out": wrote}
    if price:
        counts["cost"] = ((read - cached) * price[0] + cached * price[1] + wrote * price[2]) / 1e6
    else:
        counts["unpriced"] = read + wrote
    store.tally({f"text:{what}:{agent}:{model}": count for what, count in counts.items() if count})


def text_cost() -> float:
    """Dollars for the text models since the beginning. A model without a known price counts as an expensive one."""
    with store._db() as db:
        row = db.execute("""SELECT COALESCE(SUM(CASE WHEN name LIKE 'text:cost:%' THEN count END), 0) AS cost,
                            COALESCE(SUM(CASE WHEN name LIKE 'text:unpriced:%' THEN count END), 0) AS unpriced FROM tally""").fetchone()
    return row["cost"] + row["unpriced"] * UNKNOWN / 1e6


def today(player: str) -> dict:
    """What one player used since midnight, for the tokens app."""
    midnight = time.mktime((*time.localtime()[:3], 0, 0, 0, 0, 0, -1))
    with store._db() as db:
        rows = db.execute("""SELECT call_id, agent, kind, detail FROM events WHERE created >= ? AND call_id IN (SELECT id FROM calls WHERE player=?)
                             ORDER BY id""", (midnight, player)).fetchall()
    agents, models, calls = Counter(), defaultdict(lambda: [0, 0]), {}
    voice, requests, errors = Counter(), 0, 0
    for row in rows:
        detail, kind = json.loads(row["detail"]), row["kind"]
        if kind == "llm":
            usage = detail.get("usage") or {}
            count = (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0)
            requests += 1
            agents[row["agent"]] += count
            models[detail["model"]][0] += 1
            models[detail["model"]][1] += count
            calls[row["call_id"]] = calls.get(row["call_id"], 0) + count
        elif kind in {"tts", "stt"}:
            voice[kind] += 1
        elif kind == "error":
            errors += 1
    return {"tokens": sum(agents.values()), "requests": requests, "errors": errors, "agents": agents.most_common(),
            "models": [[name, *counts] for name, counts in sorted(models.items(), key=lambda m: -m[1][1])],
            "calls": list(calls.values())[-8:], "voice": {"tts": voice["tts"], "stt": voice["stt"]}, "demo": config.DEMO_MODE}
