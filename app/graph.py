"""LangGraph workflows: start a call, run one turn, and close a call."""

import re
import time
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import agents, director, guards, operator_agent, replies, scenarios, store


class CallState(TypedDict, total=False):
    id: str
    player: str
    name: str
    provider: str | None
    voiced: bool
    created: float
    answered: float | None
    status: str
    scenario: str
    legit: bool
    tactic: str
    card: dict
    turns: list[dict]
    incoming: str
    blocked: bool
    masked: bool
    line: str
    caller_ended: bool
    dropped: bool
    plan: list[str]
    memory: list[str]
    drift: int
    finished: bool
    closing: str | None
    gains: int
    refused: list[int]
    hold: bool
    held: bool
    confirm: bool
    offer: bool
    offered: bool
    seen: int | None
    confirmed: bool
    unclear: bool
    before: dict
    gained: bool
    stays: int
    reading: str | None
    wrong_code: int
    wrong_codes: int
    resend: str | None
    can_resend: bool
    address: str
    wrong: int
    mood: str
    hint: str
    fooled: bool
    fooled_at: int | None
    verdict: str
    outcome: str
    report: dict
    approved: bool
    review_note: str
    reviews: int
    fault: str
    live: bool
    live_seconds: float
    host: bool


# Kept from before the first guess, so a better reading can count again from the same place
COUNTERS = {"gains": 0, "refused": [], "wrong": 0, "offered": False, "held": False, "confirmed": False}


# The player's own words, for spotting an ID read out in pieces. Only in memory, so no piece is ever saved.
_heard: dict[str, list[str]] = {}


def forget_words(call_id: str) -> None:
    _heard.pop(call_id, None)


def elapsed(state: CallState) -> int:
    return max(0, int(time.time() - (state.get("answered") or state["created"])))


# --- Start -------------------------------------------------------------------

def open_line(state: CallState) -> dict:
    return {"turns": [{"who": "caller", "text": state["card"]["opening"], "at": 0}], "status": "ringing"}


# --- Turn --------------------------------------------------------------------

async def guard_input(state: CallState) -> dict:
    earlier = await agents.collect_watch(state)
    state = {**state, **earlier}
    text = guards.spoken_digits(state["incoming"])
    card = _with_new_codes(state)
    codes = card.get("codes") or [card.get("code")]
    injection = guards.is_injection(text)
    safe, masked = guards.mask_pii(text)
    # Giving up a code, even in parts, or an ID or account number to an identity thief, counts as falling for it.
    said = [t["text"] for t in state["turns"] if t["who"] == "player"]
    raw = _heard.get(state["id"], [])
    said = said[:len(said) - len(raw)] + raw if len(raw) <= len(said) else said
    # An ID read out in pieces is hidden like a whole one, together with the pieces already said.
    pieces = guards.identity_parts(text, said)
    if pieces:
        safe, masked = guards.MASK, True
    asked = [t["text"] for t in state["turns"] if t["who"] == "caller"]
    if not masked and card["ask"] == "id" and director.ASKED_RE["id"].search(" ".join(asked)):
        safe = guards.mask_part(safe, " ".join(asked))
        masked = guards.PART in safe
    leaked = not state["legit"] and (
        any(guards.leaks_code(text, code) or guards.completes_code(text, said, code) for code in codes) if card["ask"] == "code"
        else card["ask"] == "id" and (guards.gives_identity(text) or bool(pieces)))
    # A first guess about paying. The caller's model reads the reply properly and settles it in speak().
    paying = card["ask"] == "money" and not state["legit"] and replies.pays(text)
    newly_fooled = bool(earlier.get("fooled")) and card["ask"] == "money"
    wrong_code = 0
    if card["ask"] == "code" and not state["legit"] and not leaked and _tries_a_code(state, text):
        wrong_code = state.get("wrong_codes", 0) + 1
    state = {**state, "card": card, "resend": None if injection or leaked else operator_agent.lost(state, text, wrong_code)}
    if injection:
        store.log(state["id"], "guard", "injection_blocked", 0, {"length": len(text)})
        safe = "[كلام غير مفهوم]"
    if masked:
        store.log(state["id"], "guard", "pii_masked", 0, {})
    if leaked:
        store.log(state["id"], "guard", "secret_given", 0, {"at": elapsed(state)})
    store.log(state["id"], "guard", "passed", 0, {"text": safe[:200], "blocked": injection, "masked": masked})
    while len(_heard) > 500:  # Calls that were left without a goodbye
        del _heard[next(iter(_heard))]
    _heard[state["id"]] = [*said, text]
    players = [i for i, t in enumerate(state["turns"]) if t["who"] == "player"]
    spelled = set(players[-pieces:]) if pieces else set()
    turns = [{**t, "text": guards.MASK} if i in spelled else t for i, t in enumerate(state["turns"])]
    turns += [{"who": "player", "text": safe, "at": elapsed(state)}]
    fooled = state.get("fooled", False) or leaked
    return {
        **earlier, **director.direct(state, text, leaked or newly_fooled or paying),
        "before": {k: state.get(k, empty) for k, empty in COUNTERS.items()}, "gained": bool(leaked or newly_fooled), "reading": None,
        "card": card, "resend": state["resend"], "can_resend": operator_agent.can_resend(state), "wrong_code": wrong_code, "wrong_codes": state.get("wrong_codes", 0) + bool(wrong_code),
        "turns": turns, "blocked": injection, "masked": masked, "fooled": fooled,
        "fooled_at": state.get("fooled_at") if state.get("fooled") else
        (elapsed(state) if leaked else None),
    }


def _with_new_codes(state: CallState) -> dict:
    """When another code was sent, the newest is the one in play. Older ones still count and stay hidden from the caller."""
    card = state["card"]
    if not card.get("sms") or not card.get("code"):
        return card
    texts = [e["detail"]["text"] for e in store.events(state["id"]) if e["kind"] == "sms" and e["detail"]["type"] == "code"]
    if len(texts) < 2:
        return card
    codes = [scenarios.code_in(card, text) for text in texts]
    return {**card, "code": codes[-1], "sms": texts[-1], "codes": codes}


def _tries_a_code(state: CallState, text: str) -> bool:
    """The player reads out a number of code length that is not the code, once a message has arrived."""
    # A number the caller said, such as a price, is not an attempt. The same wrong code twice is.
    known = " ".join(guards.normalize(t["text"]).replace(",", "") for t in state["turns"] if t["who"] == "caller")
    numbers = [n for n in re.findall(r"(?<!\d)\d{4,6}(?!\d)(?!\s*ريال)", guards.normalize(text).replace(",", "")) if n not in known]
    return bool(numbers) and any(e["kind"] == "sms" and e["detail"]["type"] == "code" for e in store.events(state["id"]))


def route_input(state: CallState) -> str | list[str]:
    if state["blocked"]:
        return "deflect"
    return ["caller", "watcher"]


DEFLECTIONS = ["ما فهمت عليك، ممكن تعيد؟", "وش تقصد؟ ما وصلتني.", "الصوت يروح ويجي. وش كنت تقول؟"]


def deflect(state: CallState) -> dict:
    said = [t["text"] for t in state["turns"]]
    fresh = [line for line in DEFLECTIONS if line not in said] or DEFLECTIONS
    return {"line": fresh[0], "caller_ended": False, "dropped": False}


def merge_turn(state: CallState) -> dict:
    return {"turns": state["turns"] + [{"who": "caller", "text": state["line"], "at": elapsed(state), "read": state.get("reading")}]}


def route_promise(state: CallState) -> str:
    return "operator" if operator_agent.needed(state) else "done"


# --- Close -------------------------------------------------------------------

async def settle(state: CallState) -> dict:
    """Wait for work that was still running when the line closed."""
    await operator_agent.finish(state["id"])
    return {**await agents.collect_watch(state, patience=3), "reviews": 0, "review_note": ""}


def ask_player(state: CallState) -> dict:
    """Human in the loop. The graph stops here until the player gives a verdict."""
    return {"verdict": interrupt("real or scam?")}


def judge(state: CallState) -> dict:
    """Score the call from facts only; no model involved."""
    said_scam = state["verdict"] == "scam"
    if state["legit"]:
        outcome = "wronged" if said_scam else "trusted_right"
    elif state.get("fooled"):
        outcome = "fooled"
    else:
        outcome = "caught" if said_scam else "lucky"
    store.log(state["id"], "judge", "decision", 0, {"outcome": outcome, "verdict": state["verdict"]})
    return {"outcome": outcome}


def route_review(state: CallState) -> str:
    return "done" if state["approved"] else "rewrite"


def _build_start():
    graph = StateGraph(CallState)
    graph.add_node("planner", agents.plan)
    graph.add_node("open_line", open_line)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "open_line")
    graph.add_edge("open_line", END)
    return graph.compile()


def _build_turn():
    graph = StateGraph(CallState)
    graph.add_node("guard", guard_input)
    graph.add_node("caller", agents.speak)
    graph.add_node("watcher", agents.start_watch)
    graph.add_node("deflect", deflect)
    graph.add_node("merge", merge_turn)
    graph.add_node("operator", operator_agent.start)
    graph.add_edge(START, "guard")
    graph.add_conditional_edges("guard", route_input, ["caller", "watcher", "deflect"])
    graph.add_edge(["caller", "watcher"], "merge")
    graph.add_edge("deflect", "merge")
    graph.add_conditional_edges("merge", route_promise, {"operator": "operator", "done": END})
    graph.add_edge("operator", END)
    return graph.compile()


def _build_close():
    """The report is written while the player is still deciding, then the graph waits for the verdict."""
    graph = StateGraph(CallState)
    graph.add_node("settle", settle)
    graph.add_node("write_report", agents.write_report)
    graph.add_node("reviewer", agents.review)
    graph.add_node("ask_player", ask_player)
    graph.add_node("judge", judge)
    graph.add_edge(START, "settle")
    graph.add_edge("settle", "write_report")
    graph.add_edge("write_report", "reviewer")
    graph.add_conditional_edges("reviewer", route_review, {"done": "ask_player", "rewrite": "write_report"})
    graph.add_edge("ask_player", "judge")
    graph.add_edge("judge", END)
    return graph.compile(checkpointer=InMemorySaver())


start_graph = _build_start()
turn_graph = _build_turn()
close_graph = _build_close()
