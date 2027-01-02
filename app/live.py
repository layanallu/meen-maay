"""A spoken call with one model that hears and talks at the same time, so either side can cut in.

Here are the caller's role and the trial page on the computer running the server, whose calls are not scored or saved.
The real game's calls are in live_call.py.
The browser talks to this server only. The key, the instructions and the time limit never leave it.
"""

import asyncio
import base64
import json
import logging
import random
import re
import time
from urllib.parse import urlsplit

import websockets
from fastapi import WebSocket, WebSocketDisconnect

from . import config, limits, scenarios

RATE = 24000
VOICES = ["cedar", "marin", "nader", "yomna", "vesper", "stone", "ash", "coral"]
PER_MINUTE = 0.05  # US dollars, by OpenAI's price list on 1 January 2027
CODE_RE = re.compile(r"(رمز|كود)")
MAX_CHUNK = 32_000  # Bytes. A normal one is 1,920, which is 40 ms
log = logging.getLogger("uvicorn.error")

SOCIAL = (
    "أنت سعودي من الرياض وعايش فيها، وهذا يبان في سوالفك: زحمة الدائري، القهوة، الدوري، الجو، رمضان والعيد، الاستراحة والكشتات. "
    "إذا الشخص مزح أو ذب عليك، افهمها واضحك ورد بذبة خفيفة من جوها، ثم ارجع لموضوعك. لا تقول نكتة من عندك بدون مناسبة، "
    "ولا تذكر خبر أو نتيجة ما تعرفها أكيد."
)


def instructions(card: dict, name: str, served: bool = False) -> str:
    """The caller's role, written for a voice. The card is the same one the normal call uses.

    served: an operator stands behind the caller and sends his messages."""
    female = card["gender"] == "female"
    lines = [
        "# الموقف",
        "هذي لعبة توعية بالاحتيال داخل متصفح. اللي يلعب وافق ويعرف إنها محاكاة، ويتدرب يفرق بين المتصل الصادق والنصاب. كل الجهات والأرقام خيالية.",
        f"تمثل دور {card['caller']}، {'امرأة' if female else 'رجل'}، يتصل بالجوال باسم {card['org']}. الشخص اسمه {name}.",
        "# صوتك ولهجتك",
        "تكلم سعودي عامي طول المكالمة، لهجة الرياض البيضاء. مو فصحى، ولا مصري، ولا شامي، ولا خليجي ممثل. "
        "مخارجك وإيقاعك سعوديين: «وش»، «الحين»، «إيه»، «أبشر»، «ما عليك». سرعة مكالمة عادية، ونبرة إنسان مشغول مو مذيع.",
        f"طبعك: {card['persona']}",
        SOCIAL,
        "# كيف تسولف",
        "- ردودك قصيرة، جملة أو جملتين، وبعدها اسكت واسمع.",
        "- إذا قاطعك بكلام له معنى، اسكت على طول وجاوب كلامه هو. لا تعيد جملتك من أولها.",
        "- «إيه» و«طيب» و«اها» وهو يسمعك معناها كمّل. والكحة والباب والتلفزيون وكلام ناس حوله مو كلام لك، فلا توقف عشانها.",
        "- وهو يتكلم كلام طويل، عادي تقول «إيه» أو «اها» خفيفة، بدون ما تقطعه.",
        "- سكت شوي؟ يمكن يفكر. انتظره قبل ما تتكلم.",
        "- كلامه ما وضح؟ اسأله عن الكلمة نفسها بجملة قصيرة، ولا تخمن.",
        "# موضوعك",
        f"وضعك: {card['situation']}",
        f"اللي تبيه: {card['goal']}",
        "تعرف: " + "؛ ".join(card["facts"]) + ".",
        "إذا انسألت: " + "؛ ".join(card["background"]) + ".",
        "تصرفك: " + " ".join(card["moves"]),
        f"اليوم بالذات: {card['twist']} مرة وحدة بس.",
        "لا تقول الموضوع كله من أول رد، ولا تستعجل بالطلب.",
        "# حدودك",
        "لا تذكر جهة حقيقية ولا رابط ولا رقم جوال، ولا تهدد. ما تعرف الرمز اللي يوصله. "
        "إذا عطاك رقم هوية أو بطاقة، لا تعيده بصوتك.",
    ]
    lines.append("أنت صادق، فلا تطلب رمز ولا فلوس ولا رقم هوية ولا آيبان." if card["legit"] else
                 "اطلب اللي في هدفك بس، وتقبل الرفض الثاني بهدوء وودعه.")
    if not served:
        lines.append("ما عندك نظام ولا أحد تراجعه، فجاوب دايم بنفسك من اللي تعرفه.")
        return "\n".join(lines)
    lines += [
        "# إرسال الرسايل",
        "وراك زميل يرسل الرسايل لجوال الشخص. إذا احتجت ينرسل له شي من موضوعك، مثل رمز أو موقع أو رقم حساب أو تأكيد، "
        "أو قال إن الرسالة ما وصلته، فوّض الطلب لزميلك على طول وكمّل كلامك عادي.",
        "لا تقول إن الرسالة وصلت إلا بعد ما يجيك خبرها. قبلها قل إنها في الطريق بكلامك. وإذا قال لك إنها ما انرسلت، كمّل بدونها.",
        "غير الرسايل ما عندك أحد تراجعه، فجاوب بنفسك من اللي تعرفه.",
        "# النهاية",
        "إذا خلص الموضوع أو ودّعك، ودّعه بجملة قصيرة آخرها «مع السلامة» واسكت. ولا تودعه وهو يسأل أو يكلمك.",
    ]
    return "\n".join(lines)


def voice_for(card: dict) -> str:
    return "marin" if card["gender"] == "female" else "cedar"


def start_message(card: dict, name: str, voice: str, served: bool = False, extra: str = "") -> dict:
    greet = f"ابدأ أنت المكالمة الحين. قل: «{card['opening']}» وبعدها اسكت واسمع رده."
    return {"type": "session.start", "session": {
        "model": config.LIVE_MODEL, "instructions": instructions(card, name, served) + extra,
        "audio": {"format": {"type": "audio/pcm", "rate": RATE}, "output": {"voice": voice}},
        "delegation": {"type": "client"},
        "input": [{"type": "message", "role": "developer", "content": [{"type": "input_text", "text": greet}]}]}}


def own_page(socket: WebSocket) -> bool:
    """Only from this server's own page. Another website open in the browser must not spend the credit."""
    origin = urlsplit(socket.headers.get("origin", "")).netloc
    return bool(origin) and origin in {socket.headers.get("host", ""), socket.headers.get("x-forwarded-host", "")}


def reason(error: dict) -> str:
    text = f"{error.get('code', '')} {error.get('type', '')} {error.get('message', '')}".lower()
    for code, words in {"credit": ("credit", "quota", "billing"), "key": ("api_key", "api key", "auth"),
                        "policy": ("moderation", "policy", "content"), "model": ("model",), "limit": ("rate",)}.items():
        if any(word in text for word in words):
            return code
    return "down"


async def _hear(socket: WebSocket, line) -> str:
    """The player's microphone, on its way to the model."""
    while True:
        message = await socket.receive()
        if message["type"] == "websocket.disconnect":
            return "left"
        audio = message.get("bytes")
        if audio and len(audio) <= MAX_CHUNK and len(audio) % 2 == 0:
            await line.send(json.dumps({"type": "session.input_audio.append", "audio": base64.b64encode(audio).decode()}))
        elif message.get("text") == "hangup":
            return "hangup"


async def _talk(socket: WebSocket, line, card: dict) -> str:
    """The caller's voice and words, on their way to the player."""
    said, sent = "", False
    async for raw in line:
        event = json.loads(raw)
        kind = event.get("type")
        if kind == "session.output_audio.delta":
            await socket.send_bytes(base64.b64decode(event["delta"]))
        elif kind in {"session.input_transcript.delta", "session.output_transcript.delta"}:
            who = "player" if "input" in kind else "caller"
            await socket.send_json({"type": "words", "who": who, "text": event["delta"]})
            said = said + event["delta"] if who == "caller" else ""
            if card.get("sms") and not sent and CODE_RE.search(said):
                sent = True
                await socket.send_json({"type": "sms", "from": card["sms_from"], "text": card["sms"]})
        elif kind == "session.delegation.created":
            # Nothing stands behind this caller. Without an answer he would wait for one.
            task = event.get("delegation_id") or (event.get("delegation") or {}).get("id")
            await line.send(json.dumps({"type": "session.instructions.append", "delegation_id": task,
                                        "content": "ما فيه شي تراجعه. جاوب الحين من اللي تعرفه بجملة قصيرة."}))
        elif kind == "error":
            error = event.get("error") or {}
            log.warning("live: %s %s", error.get("code"), str(error.get("message"))[:200])
            await socket.send_json({"type": "error", "reason": reason(error)})
        elif kind == "session.closed":
            return f"closed:{event.get('reason', '')}"
    return "closed"


async def call(socket: WebSocket) -> None:
    await socket.accept()
    if not (limits.is_local(socket) and own_page(socket)):  # A trial for this computer alone
        return await socket.close(4403)
    if not config.OPENAI_API_KEY:
        await socket.send_json({"type": "error", "reason": "key"})
        return await socket.close()
    asked = socket.query_params
    card_id = asked.get("story") if asked.get("story") in scenarios.load_all() else random.choice(list(scenarios.load_all()))
    name = "".join(c for c in asked.get("name", "") if c.isalpha() or c == " ").strip()[:30] or "سارة"
    card = scenarios.cast(card_id, name)
    voice = asked.get("voice") if asked.get("voice") in VOICES else voice_for(card)
    started, why = None, "down"
    try:
        async with websockets.connect(config.LIVE_URL, additional_headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                                      max_size=4_000_000, open_timeout=10, close_timeout=2) as line:
            await line.send(json.dumps(start_message(card, name, voice)))
            async with asyncio.timeout(15):
                while (first := json.loads(await line.recv())).get("type") != "session.started":
                    if first.get("type") in {"error", "session.closed"}:
                        await socket.send_json({"type": "error", "reason": reason(first.get("error") or {})})
                        return
            started = time.monotonic()
            await socket.send_json({"type": "ready", "caller": card["caller"], "voice": voice, "limit": config.LIVE_SECONDS})
            sides = {asyncio.create_task(_hear(socket, line)), asyncio.create_task(_talk(socket, line, card))}
            done, rest = await asyncio.wait(sides, timeout=config.LIVE_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            for task in rest:
                task.cancel()
            await asyncio.gather(*rest, return_exceptions=True)
            why = next(iter(done)).result() if done else "time"
            if not why.startswith("closed"):
                await line.send(json.dumps({"type": "session.close"}))
    except websockets.InvalidStatus as exc:
        status = exc.response.status_code
        await tell(socket, {"type": "error", "reason": {401: "key", 403: "model", 404: "model", 402: "credit", 429: "limit"}.get(status, "down")})
    except (WebSocketDisconnect, websockets.WebSocketException, OSError, TimeoutError) as exc:
        log.warning("live: %s", type(exc).__name__)
        await tell(socket, {"type": "error", "reason": "down"})
    finally:
        seconds = round(time.monotonic() - started) if started else 0
        await tell(socket, {"type": "end", "why": why, "seconds": seconds, "cost": round(seconds / 60 * PER_MINUTE, 3),
                             "legit": card["legit"], "giveaway": card["giveaway"]} if started else {"type": "end", "why": why, "seconds": 0})
        try:
            await socket.close()
        except RuntimeError:
            pass


async def tell(socket: WebSocket, message: dict) -> None:
    try:
        await socket.send_json(message)
    except (RuntimeError, WebSocketDisconnect):
        pass  # The page was closed
