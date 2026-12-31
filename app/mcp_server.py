"""MCP server with the tools the agents use. The app connects in process.

It also runs alone over stdio for any MCP client: python -m app.mcp_server
"""

import random
from typing import Literal

from mcp.server import MCPServer

from . import guards, knowledge, round_data, scenarios, store

server = MCPServer("meen-maay", log_level="WARNING")
Kind = Literal["code", "account", "location", "confirmation"]
MAX_COPIES = 3  # The first message and two more, so nobody can empty the caller by asking forever


def _compose(state: dict, kind: Kind, earlier: list[dict] | tuple = ()) -> tuple[str, str] | None:
    """Message text comes from templates, so a model picks what to send but never writes a code or an account."""
    card = state["card"]
    if earlier and kind == "code":
        # A second code is a different one, as with any real service
        used = {scenarios.code_in(card, m["text"]) for m in earlier} | {card["code"]}
        return card["sms_from"], card["sms"].replace(card["code"], scenarios.new_code(used))
    if earlier:
        return earlier[-1]["from"], earlier[-1]["text"]
    sender = round_data.SENDERS.get(card["org"], card["org"])
    if kind == "code":
        return (card["sms_from"], card["sms"]) if card.get("sms") else None
    if kind == "account":
        if state["legit"] or card["ask"] != "money":
            return None
        amount = card["amount"] + (" ريال" if card["amount"].isdigit() else "")
        # A private account comes from a private number, never from the company's own sender name.
        # The number is not a real one, and the IBAN has impossible check digits.
        iban = round_data.numbers(tail=f"{random.randint(1000, 4000)}")["iban"]
        # Spaces that do not break keep the number in order inside Arabic text
        return f"000\u00a0000\u00a0{random.randint(1000, 9999)}", f"آيبان الحساب:\n{iban}\nالاسم: {card['caller']}\nالمبلغ: {amount}"
    if kind == "location":
        return (sender, f"الموقع: {card['location']}") if card.get("location") else None
    return sender, f"تم تسجيل ردك مع {card['caller']}. شكرًا لوقتك."


@server.tool()
def send_message(call_id: str, kind: Kind, again: bool = False, turn: int = 0) -> dict:
    """Send one text message to the player's simulated phone during or right after the call.

    code: the verification code the caller mentioned. account: bank details for a transfer.
    location: an address the caller promised. confirmation: a short confirmation the caller promised.
    again: true to send another one when the first was lost, never arrived or did not work. A new code replaces the old.
    """
    state = store.load_call(call_id)
    if not state or state["status"] not in {"active", "ended"}:
        return {"sent": False, "reason": "no live call"}
    earlier = [e["detail"] for e in store.events(call_id) if e["kind"] == "sms" and e["detail"]["type"] == kind]
    if earlier and not again:
        return {"sent": False, "reason": "already sent, use again to send another"}
    if len(earlier) >= MAX_COPIES:
        return {"sent": False, "reason": "sent too many times"}
    message = _compose(state, kind, earlier)
    if not message:
        return {"sent": False, "reason": f"this caller may not send: {kind}"}
    store.log(call_id, "operator", "sms", 0, {"type": kind, "from": message[0], "text": message[1], "turn": turn, "copy": len(earlier) + 1})
    return {"sent": True, "from": message[0], "kind": kind}


@server.tool()
def player_history(player: str) -> list[dict]:
    """The player's latest finished calls, newest first: scenario, tactic and outcome."""
    return [{k: c[k] for k in ("scenario", "tactic", "outcome")} for c in store.history(player) if c["outcome"]]


@server.tool()
def find_lessons(query: str) -> list[dict]:
    """Search the awareness notes for the lessons that best match a situation described in Arabic."""
    return knowledge.search(guards.mask_pii(query)[0])


@server.resource("scenarios://topics")
def topics() -> str:
    """The call topics the game covers."""
    return "\n".join(f"{key}: {value['label']}" for key, value in scenarios.topics().items())


@server.prompt()
def awareness_tip(situation: str) -> str:
    """Turn a described call into one practical tip."""
    lessons = "\n".join(f"- {n['title']}: {n['text']}" for n in knowledge.search(situation))
    return f"الموقف: {situation}\n\nدروس قريبة:\n{lessons}\n\nاكتب نصيحة وحدة عملية بلهجة سعودية."


if __name__ == "__main__":
    server.run()
