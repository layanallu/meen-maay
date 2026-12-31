"""Builds the simulated phone around a call: messages, files, bank account and app content.

Everything is invented. What the apps show is honest evidence, so a careful player can check a caller's story.
"""

import json
import random
import re
from datetime import date, datetime, time, timedelta
from functools import lru_cache

from . import config, round_data


@lru_cache
def _content() -> dict:
    return json.loads((config.ROOT / "phone.json").read_text(encoding="utf-8"))


def _fake_id() -> str:
    """Ten digits that fail the real checksum, so they can never belong to anyone."""
    digits = [1, *(random.randint(0, 9) for _ in range(8))]
    total = sum(sum(divmod(d * 2, 10)) if i % 2 == 0 else d for i, d in enumerate(digits))
    return "".join(map(str, digits)) + str(((10 - total % 10) % 10 + 5) % 10)


def _payday(messages: list[dict], salary: str) -> list[dict]:
    """Date the salary and what follows it, and return the matching rows of the bank statement.

    Both days belong to the same month, and both have passed."""
    today = date.today()
    month = today if today.day > 28 else today.replace(day=1) - timedelta(days=1)
    ago = {}
    for message in messages:
        if day := message.pop("day", None):
            passed = datetime.now() - datetime.combine(month.replace(day=day), time(9, 12))
            ago[day] = message["ago"] = int(passed.total_seconds() // 60)
    messages.sort(key=lambda message: -message["ago"])
    paid = int(salary.replace(",", ""))
    return [{"text": "إيداع راتب", "ago": ago[27], "amount": f"{paid}.00"},
            {"text": "إيجار وأقساط وفواتير", "ago": ago[28] + 30, "amount": f"-{paid - 240}.00"}]


def _content_for(address: str, ids: dict) -> dict:
    """Friends, chats, photos and plans that fit the player. An unclear name gets a neutral phone."""
    salary = random.choice(["8,150", "9,400", "7,600"])
    raw = json.dumps(_content(), ensure_ascii=False).replace("{salary}", salary)
    for key,value in ids.items():
        raw = raw.replace("{"+key+"}",value)
    # "وصلت<ي|>" keeps the first form for a woman and the second for a man.
    raw = re.sub(r"<([^<>|]*)\|([^<>|]*)>", lambda m: m.group(1 if address == "female" else 2), raw)
    data = json.loads(raw)
    own = data.pop("people")[address if address in {"female", "male"} else "unknown"]
    for key in ("threads", "transactions", "lockscreen"):
        own[key] = data[key] + own[key]
    bank = next(t for t in own["threads"] if t["from"] == "DeeraBank")
    own["transactions"] += _payday(bank["messages"], salary)
    own["transactions"].sort(key=lambda item: item["ago"])
    return {**data, **own}


_WANTS_ID = re.compile(r"هوي")
_WANTS_BANK = re.compile(r"[آا]يبان|رقم (?:ال)?حساب|رقم (?:ال)?بطاق")
_WANTS_NOTHING = re.compile(r"(?:ما|مو)\s+(?:[أا]حتاج|نحتاج|[أا]بي|نبي|لازم)")


def offer_for(card: dict, line: str) -> str | None:
    """The app to bring up when a caller asks for something the phone holds.

    Only for callers who are after it. An honest "the ID is for the contract" or a thief's "I will send
    you the account" must not open the player's own details."""
    if card["ask"] != "id" or _WANTS_NOTHING.search(line):
        return None
    return "files" if _WANTS_ID.search(line) else "bank" if _WANTS_BANK.search(line) else None


def update_for(card: dict, kind: str) -> dict | None:
    """What the matching app shows from the moment a message arrives. Never sent earlier, so it spoils nothing."""
    if kind == "code":
        return card.get("update")
    if kind == "location":
        return {"app": round_data.ROUTES[card["topic"]], "text": "عنوان الموعد وصلك برسالة."}
    return None


def build(name: str, card: dict, address: str = "unknown") -> dict:
    ids = card.get("numbers") or round_data.numbers()
    data = _content_for(address,ids)
    born = date(1990, 1, 1) + timedelta(days=random.randint(0, 5000))
    # The app that belongs to the call's topic tells the truth about it.
    def evidence(topic: str, otherwise: str) -> str:
        return card["evidence"] if card["topic"] == topic and card.get("evidence") else otherwise

    def store_note(topic: str, app: str, otherwise: str) -> str:
        return evidence(topic, next((n["text"] for n in card["notices"] if n["app"] == app), otherwise))

    bill = next((m.group(1) for n in card["notices"] if n["app"] == "WASL"
                 for m in [re.search(r"([\d,]+) ريال", n["text"])] if m), random.choice(["172", "143", "206"]))
    # Purchases announced by the bank also appear in its app.
    spent = [m.group(1) for n in card["notices"] if n["app"] == "DeeraBank"
             for m in [re.search(r"([\d.,]+) ريال", n["text"])] if m]
    data["transactions"] = [{"text": "عنوان القهوة", "ago": 5, "amount": f"-{a}"} for a in spent] + data["transactions"]
    interruptions = data.pop("interruptions")
    earlier = sorted(random.sample(data["lockscreen"], 3), key=lambda n: -n["ago"])
    return round_data.records(card, {
        **data,
        "lockscreen": earlier,
        "interruption": random.choice(interruptions),
        "identity": {"name": name, "id": _fake_id(), "born": f"{born:%Y/%m/%d}",
                     "expires": f"{date.today() + timedelta(days=random.randint(400, 1500)):%Y/%m/%d}"},
        "bank": {**ids, "balance": f"{random.randint(180, 460)}.{random.randint(10, 99)}",
                 "pending": evidence("bank", "ما فيه عمليات معلقة ولا حوالات واردة.")},
        "application": store_note("job", "LinkedOut", "طلبك ضمن 1,204 متقدم. بالتوفيق."),
        "shop": store_note("delivery", "متجر هبّة", "ما عندك طلبات. سلتك فيها شاحن من سنة."),
        "market": store_note("sale", "سوق الحي", "ما عندك إعلانات. الأغراض اللي بتبيعها للحين في المستودع."),
        "homes": store_note("rent", "دار سكن", "ما عندك طلبات إيجار."),
        "telecom": {"line": f"000 000 {random.randint(1000, 9999)}", "plan": "وصل 60", "bill": card.get("bill") or bill,
                    "left": 6, "total": 60, "note": evidence("telecom", "ما عندك طلبات ولا بلاغات.")},
    })
