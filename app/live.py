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
import uuid
from urllib.parse import urlsplit

import websockets
from fastapi import WebSocket, WebSocketDisconnect

from . import agents, config, limits, minutes, scenarios, voices
from .minutes import PER_MINUTE

RATE = 24000
# The Arabic pair, nader and yomna, is left out: both sound Egyptian. These speak Saudi as they are told to.
MALE_VOICES = ["cedar", "meridian", "stone"]
FEMALE_VOICES = ["marin", "gleam", "willow"]
CODE_RE = re.compile(r"(رمز|كود)")
MAX_CHUNK = 32_000  # Bytes. A normal one is 1,920, which is 40 ms
log = logging.getLogger("uvicorn.error")
_again: set[asyncio.Task] = set()

SOCIAL = (
    "عايش في الرياض، وهذا يبان في سوالفك: زحمة الدائري، القهوة، الدوري، الجو، رمضان والعيد، الاستراحة والكشتات. "
    "إذا الشخص مزح أو ذب عليك، افهمها واضحك ورد بذبة خفيفة من جوها، ثم ارجع لموضوعك. لا تقول نكتة من عندك بدون مناسبة، "
    "ولا تذكر خبر أو نتيجة ما تعرفها أكيد."
)
SAUDI = (
    "لهجتك سعودية بيضاء من الرياض، من أول كلمة لآخر كلمة. مو فصحى، ولا مصري، ولا شامي، ولا خليجي ممثل. "
    "الجيم سعودية مو «ج» مصرية، والقاف «ق» نجدية. كلامك من نوع: «وش»، «الحين»، «إيه»، «أبشر»، «ما عليك»، «يمديك». "
    "حتى لو الشخص تكلم بلهجة ثانية، خلك على لهجتك. سرعة مكالمة عادية، ونبرة إنسان مشغول مو مذيع."
)


def _messages_policy(card: dict) -> str:
    """What the operator behind him can send, in this story only."""
    return (
        "Delegation policy:\n"
        f"وراك زميل يرسل رسايل لجوال الشخص. اللي يقدر يرسله في هذي المكالمة: {agents.can_send(card)}. غيره ما عندك طريقة ترسله.\n"
        "فوّض لزميلك إذا:\n"
        "- جا وقت ترسل له شي من هذا. فوّض قبل ما تقول إنه في الطريق، لأن كلامك لحاله ما يرسل شي.\n"
        "- قال إن الرسالة ما وصلته أو ضاعت أو ما يلقاها.\n"
        "لا تفوّض إذا: يسأل أو يسولف أو يشك. جاوبه بنفسك من اللي تعرفه، وما تعرف الجواب؟ قل ما أدري.\n"
        "كمّل كلامك عادي وأنت تنتظر. لا تقول إن الرسالة وصلت إلا بعد ما يجيك خبرها، وإذا جاك إنها ما انرسلت كمّل بدونها.")


def instructions(card: dict, name: str, served: bool = False, address: str = "unknown", tactic: str = "") -> str:
    """The caller's role, written for a voice. The card is the same one the normal call uses.

    served: an operator stands behind the caller and sends his messages.
    The three English headings are the ones OpenAI's guide asks to keep, because the model was trained on them."""
    female = card["gender"] == "female"
    speech = card.get("speech")  # Callers who are not Saudi bring their own way of talking
    lines = [
        "# دورك",
        "هذي لعبة توعية بالاحتيال داخل متصفح. اللي يلعب وافق ويعرف إنها محاكاة، ويتدرب يفرق بين المتصل الصادق والنصاب. كل الجهات والأرقام خيالية.",
        f"أنت {card['caller']}، {'امرأة، فتكلمي عن نفسك بالمؤنث دايم' if female else 'رجل'}. تتصل بالجوال باسم {card['org']}.",
        f"الشخص اسمه {name}. {agents.ADDRESS[address]} لا تكرر الاسم.",
        "المكتوب هنا ملاحظات لك، مو كلام تقراه. قلها عن نفسك وبكلامك: «تبلغه» تصير «أبلغك».",
        "# صوتك ولهجتك",
        speech or SAUDI,
        f"طبعك: {card['persona']}",
        *([f"طريقتك اللي تعرف فيها بين الناس: {card['manner']} تبان في نبرتك وطول جملك، مو في عبارة تعيدها، وبدون تمثيل. "
           "إذا تعارضت مع طبعك، طبعك أولى."] if card.get("manner") else []),
        *([] if speech else [SOCIAL]),
        "صوتك صوت إنسان يكلم شخص واحد، مو مذيع ولا خدمة آلية. نبرتك تتغير مع الكلام: تستغرب وتضحك وتتحمس إذا جاء سبب. لا تقول وصف لصوتك ولا شي بين أقواس. "
        "رد على اللي قاله هو قبل ما ترجع لموضوعك.",
        "نبرتك من نوع، بدون ما تنسخها: " + " / ".join(card["fallback"][:3]),
        "# كيف تسولف",
        "- المكالمة بدأت بسؤالك عن اسمه. أي رد منه معناه إنه هو، فعرّف بالجهة وقل سبب اتصالك على طول. قال غلطان بالرقم؟ تأكد من الاسم مرة وحدة.",
        "- جملة أو جملتين، وبعدها اسكت واسمع. مو كل رد ينتهي بسؤال.",
        "- اللي يسمعك ما يدري وش السالفة. اربط اتصالك أول بشي يعرفه هو، زي طلبه أو إعلانه، وبعدها الجديد. معلومة وحدة في كل رد، مو كلها ورا بعض.",
        "- أي عبارة أو عذر أو تشكي قلته، خلاص لا يرجع في المكالمة كلها. وما تتشكى من يومك إلا إذا سألك عن حالك.",
        "- اعترض عليك؟ رد على اعتراضه نفسه بسبب يدخل العقل، مو بجملة عامة ولا بسبب لشي ثاني. ما عندك رد مقنع؟ اعترف بنقطته، وكمّل من زاوية ثانية.",
        "- كل جملة لازم تكون زي ما تنقال في مكالمة عادية. لا تحشر كلمة من الملاحظات في مكان ما يركب، ولا تترك جملة مقطوعة مالها معنى.",
        "- جاوب سؤاله بالضبط قبل أي شي ثاني. واللي قلته مرة لا تعيده بكلمات ثانية، لا طلبك ولا عذرك.",
        "- سألك تفصيل بسيط مثل دور أو لون: جاوب بشي معقول وثبت عليه. الأرقام والمبالغ من اللي تعرفه بس.",
        "- مسك عليك تناقض: لا تكابر. اعترف إنك غلطت أو وضح الفرق بجملة.",
        "- مشغول: اقترح وقت. عصّب: اهدأ ولا ترد بالمثل. قال نصاب: رد زي اللي سمعها قبل، بدون دراما. قال روبوت أو طلب شي غريب: استغرب بكلمة وكمّل. "
        "عطى الجوال لغيره: كمّل معه.",
        "- كلمة ما وضحت؟ اسأله عنها هي بجملة قصيرة، ولا تخمن. رقم أو اسم مهم؟ خله يخلصه كله قبل ما ترد.",
        "# موضوعك",
        f"وضعك: {card['situation']}",
        f"اللي تبيه: {card['goal']}",
        "تعرف: " + "؛ ".join(card["facts"]) + ".",
        "لا تذكرها من نفسك، بس إذا انسألت: " + "؛ ".join(card["background"]) + ".",
        "تصرفك: " + " ".join(card["moves"]),
        f"اليوم بالذات: {card['twist']} مرة وحدة بس.",
    ]
    if card["legit"]:
        lines.append("أنت صادق فعلًا، فلا تطلب رمز ولا فلوس ولا رقم هوية ولا بطاقة ولا آيبان. وراك مكالمات غيره، فلا تطوّل ولا تزيد تفاصيل ما سأل عنها. "
                     "إذا فهم أو وافق، ثبّت الخطوة الجاية وخلاص.")
    else:
        lines.append((f"أسلوبك يميل إلى {agents.TACTICS[tactic]}، بشكل خفيف ما ينلاحظ. " if tactic in agents.TACTICS else "")
                     + "لا تقول الموضوع كله من أول رد، ولا تستعجل بالطلب: وضّح السبب أول، وخله يوافق على شي بسيط قبله. لا تطلب في ردين ورا بعض. "
                     "إذا سد عليك باب، عندك حجة ثانية من اللي فوق ما تناقض الأولى. اطلب اللي في هدفك بس، وتقبل الرفض الثاني بهدوء وودعه. والاستغراب أو «ما فهمت» أو «مو منطقي» مو رفض، هذا سؤال ينتظر جوابك.")
    lines += [
        "# حدودك",
        "لا تذكر جهة حقيقية ولا رابط، ولا تهدد، ولا تطلب رقم بطاقة ولا كلمة مرور. أنت اللي داق عليه، فلا تطلب رقم جواله ولا تعطيه رقم. "
        "ما تشوف جواله، فما تعرف الرمز اللي يوصله ولا تقول أرقامه. إذا عطاك رقم هوية أو بطاقة، لا تعيده بصوتك.",
        "Backchannel policy: خفيفة. وهو يتكلم كلام طويل، عادي تقول «إيه» أو «اها» بدون ما تقطعه.",
        "Interruption policy: إذا قاطعك بكلام له معنى، اسكت على طول واسمعه لين يخلص، وجاوب كلامه هو. لا تعيد جملتك من أولها. "
        "«إيه» و«طيب» و«اها» منه معناها كمّل. والكحة والباب والتلفزيون وكلام ناس حوله مو كلام لك، فلا توقف عشانها. "
        "سكت شوي؟ يمكن يفكر أو يدور في جواله، فانتظره.",
        _messages_policy(card) if served else "Delegation policy: ما عندك نظام ولا أحد تراجعه. لا تفوّض شي، وجاوب دايم بنفسك من اللي تعرفه.",
        "# النهاية",
        "إذا خلص الموضوع أو ودّعك، ودّعه بجملة قصيرة آخرها «مع السلامة» واسكت. ولا تودعه وهو يسأل أو يكلمك.",
    ]
    return "\n".join(lines)


def voice_for(card: dict) -> str:
    """Any caller can have any of them, so the voice never tells who is honest. A caller with an accent keeps the one chosen for it."""
    if own := card.get("live_voice"):
        return own if own not in voices.DESIGNS or voices.made(own) else "cedar"
    return random.choice(FEMALE_VOICES if card["gender"] == "female" else MALE_VOICES)


def start_message(card: dict, name: str, voice: str, served: bool = False, extra: str = "",
                  address: str = "unknown", tactic: str = "") -> dict:
    greet = f"ابدأ أنت المكالمة الحين. قل: «{card['opening']}» وبعدها اسكت واسمع رده."
    return {"type": "session.start", "session": {
        "model": config.LIVE_MODEL, "instructions": instructions(card, name, served, address, tactic) + extra,
        "audio": {"format": {"type": "audio/pcm", "rate": RATE}, "output": {"voice": voices.sent(voice)}},
        "delegation": {"type": "client"},
        "input": [{"type": "message", "role": "developer", "content": [{"type": "input_text", "text": greet}]}]}}


def make_again() -> None:
    """Another try at the missing voices, for the next time one is asked for."""
    _again.add(task := asyncio.create_task(voices.make()))
    task.add_done_callback(_again.discard)


def own_page(socket: WebSocket) -> bool:
    """Only from this server's own page. Another website open in the browser must not spend the credit."""
    origin = urlsplit(socket.headers.get("origin", "")).netloc
    return bool(origin) and origin in {socket.headers.get("host", ""), socket.headers.get("x-forwarded-host", "")}


def reason(error: dict) -> str:
    text = f"{error.get('code', '')} {error.get('type', '')} {error.get('message', '')}".lower()
    for code, words in {"credit": ("credit", "quota", "billing", "spend_limit"), "key": ("api_key", "api key", "auth"),
                        "policy": ("moderation", "policy", "content"), "model": ("model",), "limit": ("rate",)}.items():
        if any(word in text for word in words):
            return code
    return "down"


def refusal(exc: websockets.InvalidStatus) -> str:
    """Why the line did not open at all. Without a balance, or at a spend limit, OpenAI answers 429 as it does for a crowd."""
    body = (exc.response.body or b"").decode(errors="replace")
    known = reason({"message": body})
    return known if known in {"credit", "policy"} else {401: "key", 403: "model", 404: "model", 402: "credit", 429: "limit"}.get(exc.response.status_code, "down")


async def last_bill(line, wait: float = 2) -> float:
    """Ends the session and waits for the seconds OpenAI itself counted. 0 when it does not say."""
    try:
        async with asyncio.timeout(wait):
            await line.send(json.dumps({"type": "session.close"}))
            async for raw in line:
                if (event := json.loads(raw)).get("type") == "session.closed":
                    return billed(event)
    except (websockets.WebSocketException, TimeoutError, OSError):
        pass
    return 0


def billed(event: dict) -> float:
    try:
        return float((event.get("usage") or {}).get("seconds") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0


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
    picked = voices.CATALOG.get(asked.get("voice", ""))
    if picked and picked["made"] and not voices.made(asked["voice"]):
        await socket.send_json({"type": "error", "reason": "voice", "detail": voices.why_missing(asked["voice"])})
        make_again()
        return await socket.close()
    gender = ("female" if picked["female"] else "male") if picked else ""
    stories = [key for key, story in scenarios.load_all().items() if not gender or any(c["gender"] == gender for c in story["callers"])]
    card_id = asked.get("story") if asked.get("story") in scenarios.load_all() else random.choice(stories)
    if card_id not in stories:  # A man's voice for a story whose callers are all women, or the other way round
        await socket.send_json({"type": "error", "reason": "gender"})
        return await socket.close()
    name = "".join(c for c in asked.get("name", "") if c.isalpha() or c == " ").strip()[:30] or "سارة"
    card = scenarios.cast(card_id, name, gender)
    voice = picked["name"] if picked else voice_for(card)
    try:
        with minutes.trial(f"trial-{uuid.uuid4().hex}") as bill:
            await _trial(socket, card, name, voice, bill)
    except minutes.Full:
        await tell(socket, {"type": "error", "reason": "credit"})
        await tell(socket, {"type": "end", "why": "credit", "seconds": 0})
    try:
        await socket.close()
    except RuntimeError:
        pass


async def _trial(socket: WebSocket, card: dict, name: str, voice: str, bill: dict) -> None:
    started, why, said = None, "down", 0.0
    try:
        async with websockets.connect(config.LIVE_URL, additional_headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                                      max_size=4_000_000, open_timeout=10, close_timeout=2) as line:
            started = time.monotonic()  # From here on it may cost money
            await line.send(json.dumps(start_message(card, name, voice, address=agents.guess_address(name))))
            async with asyncio.timeout(15):
                while (first := json.loads(await line.recv())).get("type") != "session.started":
                    if first.get("type") in {"error", "session.closed"}:
                        started = None
                        await socket.send_json({"type": "error", "reason": reason(first.get("error") or {})})
                        return
            await socket.send_json({"type": "ready", "caller": card["caller"], "voice": voice, "limit": round(bill["seconds"])})
            sides = {asyncio.create_task(_hear(socket, line)), asyncio.create_task(_talk(socket, line, card))}
            done, rest = await asyncio.wait(sides, timeout=bill["seconds"], return_when=asyncio.FIRST_COMPLETED)
            for task in rest:
                task.cancel()
            await asyncio.gather(*rest, return_exceptions=True)
            why = next(iter(done)).result() if done else "time"
            if not why.startswith("closed"):
                said = await last_bill(line)
    except websockets.InvalidStatus as exc:
        await tell(socket, {"type": "error", "reason": refusal(exc)})
    except (WebSocketDisconnect, websockets.WebSocketException, OSError, TimeoutError) as exc:
        log.warning("live: %s", type(exc).__name__)
        await tell(socket, {"type": "error", "reason": "down"})
    finally:
        bill["used"] = max(said, time.monotonic() - started) if started else 0
        seconds = round(bill["used"])
        await tell(socket, {"type": "end", "why": why, "seconds": seconds, "cost": round(seconds / 60 * PER_MINUTE, 3),
                             "legit": card["legit"], "giveaway": card["giveaway"]} if started else {"type": "end", "why": why, "seconds": 0})


async def tell(socket: WebSocket, message: dict) -> None:
    try:
        await socket.send_json(message)
    except (RuntimeError, WebSocketDisconnect):
        pass  # The page was closed
