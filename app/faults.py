"""Turns technical failures into one short code. The interface tells the player what happened in plain words."""

import re

from . import store

# Checked in order. When models fail for different reasons, the one that recovers first is the one to report.
RULES = [("limit", r"429(?! daily)|rate_limit|quota"), ("offline", r"Connect|Network|DNS"),
         ("slow", r"Timeout|408|late"), ("down", r"http 5|empty|Protocol|Read|Write"), ("daily", r"daily"),
         ("credit", r"402|insufficient|credit"), ("key", r"401|403"), ("model", r"400|404")]


def code(*errors: str) -> str:
    return next((name for name, pattern in RULES if any(re.search(pattern, e, re.IGNORECASE) for e in errors)), "unknown")


def brain(call_id: str) -> dict:
    """Why no model could answer the last reply."""
    failed = {}
    for event in reversed(store.events(call_id)):
        if event["kind"] == "turn":
            break
        if event["kind"] == "error" and event["agent"] == "caller":
            failed.setdefault(event["detail"].get("model", event["detail"]["provider"]), event["detail"]["error"])
    return {"reason": f"brain:{code(*failed.values())}", "tech": "، ".join(f"{k}: {v}" for k, v in failed.items())}
