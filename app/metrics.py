"""Numbers behind the monitoring page, computed from the event log."""

import json
import time
from collections import Counter, defaultdict

from . import config, store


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


def today() -> dict:
    """Consumption since midnight, for the tokens app."""
    midnight = time.mktime((*time.localtime()[:3], 0, 0, 0, 0, 0, -1))
    with store._db() as db:
        rows = db.execute("SELECT call_id, agent, kind, detail, created FROM events WHERE created >= ? ORDER BY id",
                          (midnight,)).fetchall()
    agents, models, calls = Counter(), defaultdict(lambda: [0, 0]), {}
    voice, requests, errors = {"tts": {"used": 0}, "stt": {"used": 0}}, 0, 0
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
        elif kind in voice:
            voice[kind]["used"] += 1
            if "left" in detail:
                voice[kind] |= {"left": detail["left"], "of": detail["of"]}
        elif kind == "error":
            errors += 1
    return {"tokens": sum(agents.values()), "requests": requests, "errors": errors, "agents": agents.most_common(),
            "models": [[name, *counts] for name, counts in sorted(models.items(), key=lambda m: -m[1][1])],
            "calls": list(calls.values())[-8:], "voice": voice, "demo": config.DEMO_MODE}
