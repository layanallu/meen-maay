"""Operator: the hands of the call. It hears what the caller promised and does it through MCP tools.

It runs beside the conversation in a short reason-act-observe loop, so it never delays the voice.
"""

import asyncio
import json
import re

from . import config, replies, store, tools
from .llm import LLMError, chat
from .mcp_server import MAX_COPIES

PROMISE_RE = re.compile(r"(رمز|كود|رسالة|برسل|أرسل|ارسل|بيوصلك|وصلك|يوصلك|بتوصلك|تأكيد|الموقع|رقم الحساب)")
MAX_STEPS = 2
EXPLAINED = 10  # Words the caller says between two replies of the player, before any message may leave
EARLY = "بدري"
_running: dict[str, asyncio.Task] = {}

# "Shall I send it?" is a question, not a promise. Nothing goes out until the player answers.
OFFER_RE = re.compile(r"(?<!\w)[وف]?(إذا |اذا |لو )?(تبي|تبين|تبيني|تبغى|تبغين|تبيه|ودك|حاب|حابة|تحب|تحبين|يناسبك|ممكن|أقدر|اقدر)(?!\w).*(رسل|يوصلك)")
CONDITION_RE = re.compile(r"(?<!\w)[وف]?(إذا|اذا|لو)(?!\w).*رسل")
ASKS_TO_SEND_RE = re.compile(r"^\s*(طيب|تمام|أجل|اجل|زين)?[،\s]*[أا]رسل[^،]*؟$")
AGAIN_RE = re.compile(r"(رسل|يوصلك|توصلك|يجيك|تجيك).*(ثاني|جديد|مرة ثانية)|(أعيد|اعيد|بعيد) (لك )?([إا]رسال|[أا]رسل)")
SENDS_RE = re.compile(r"(?<!\w)(ب?[أا]?رسل\w*|بي?وصلك|بتوصلك|يوصلك|توصلك|بيجيك|بتجيك|[أا]عيد\w*|بعيد\w*)(?!\w)")
# The player says that a message was lost. Other things also "did not arrive", such as a parcel or a salary.
LOST_RE = re.compile(
    r"(?<!\w)(ما (وصل|جا|انرسل|[أا]رسلت|لقيت|طلع|شفت)\w*|ما فيه? (رسالة|رمز|كود|شي)|انحذف\w*|حذفت\w*|انمسح\w*|مسحت\w*|ضاع\w*|ضيعت\w*|اختف\w*|"
    r"(الرمز|الكود|الرسالة|الحساب) (راح|انتهى|انتهت)\w*|راحت?( \w+)? (الرمز|الكود|الرسالة|الحساب)|"
    r"([أا]?رسل|عطني|عطيني|[أا]بي|[أا]بغى)\w* .*(رمز|كود|رسالة|وحدة|واحد) (ثاني|جديد)\w*|([أا]?رسل|عيد)\w* .*(مرة ثانية|من جديد)|عيدي? [إا]?رسال\w*)(?!\w)")
_OTHER_THINGS_RE = re.compile(r"(شحن|طرد|طلب|مندوب|فلوس|مبلغ|حوال|راتب|فاتور|خصم|غرض|سوّ?اق|بطاق)")


def sent_to(call_id: str) -> list[str]:
    """What really left for this phone, from the record."""
    return [e["detail"]["type"] for e in store.events(call_id) if e["kind"] == "sms"]


def _on_its_way(state: dict, sent: list[str]) -> bool:
    return state.get("seen") is not None and len(sent) > state["seen"]


def can_resend(state: dict) -> bool:
    """Whether a message has reached the phone and another copy is still possible."""
    sent = sent_to(state["id"])
    return bool(sent) and not _on_its_way(state, sent) and sent.count(sent[-1]) < MAX_COPIES


def _surely_again(state: dict, kind: str) -> bool:
    """Clear from the words alone. Anything else is for the model to judge from the conversation."""
    return state.get("resend") == kind or bool(AGAIN_RE.search(_promised(state["line"])))


def lost(state: dict, text: str, wrong_codes: int = 0) -> str | None:
    """The kind of message to send again, when the player lost it or the code keeps failing."""
    sent = sent_to(state["id"])
    if _on_its_way(state, sent):
        return None  # Still on its way, so it only needs a moment
    kind = "code" if wrong_codes == 2 and "code" in sent else sent[-1] if sent and _says_lost(text) else None
    return kind if kind and sent.count(kind) < MAX_COPIES else None


def _says_lost(text: str) -> bool:
    about_message = re.search(r"(رمز|كود|رسال)", text)
    return bool(LOST_RE.search(text)) and bool(about_message or not _OTHER_THINGS_RE.search(text))


def _promised(line: str) -> str:
    """The line without its offers and without questions that say nothing about a code."""
    kept = []
    for part in re.findall(r"[^.؟!]+[.؟!]?", line):
        code = re.search(r"(رمز|كود|الأرقام)", part)
        asks = part.rstrip().endswith("؟")
        if asks and (OFFER_RE.search(part) or ASKS_TO_SEND_RE.search(part) or not code and not re.search(r"(برسل|رسلت|وصلك)", part)):
            continue
        if not code and (CONDITION_RE.search(part) or OFFER_RE.search(part)):
            continue
        kept.append(part)
    return "".join(kept)


def _wants_it(state: dict) -> bool:
    """An account number goes out only to someone who agreed to pay or asked for it."""
    text, reading = state["turns"][-2]["text"], state.get("reading")
    if reading in {"رفض", "بيقفل"}:
        return False
    return bool(state.get("confirm") or state.get("closing") == "got" or reading in {"وافق", "بيدفع"} or replies.pays(text)
                or _says_lost(text) or not reading and replies.agrees(text))


def _accepted_offer(state: dict) -> str | None:
    """What the caller offered to send in his previous line, if the player has just said yes."""
    turns = state["turns"]
    if len(turns) < 3 or not _wants_it(state):
        return None
    offered = next((p for p in re.findall(r"[^.؟!]+[.؟!]?", turns[-3]["text"]) if p not in _promised(turns[-3]["text"])), "")
    return _by_rules(state["card"], offered) if "رسل" in offered else None


def _allowed(state: dict) -> dict[str, bool]:
    """What may be sent after this line. The value says whether it would be another copy."""
    sent, line = sent_to(state["id"]), _promised(state["line"])
    refused = state.get("reading") in {"رفض", "بيقفل"}
    promises, accepted = bool(PROMISE_RE.search(line)), _accepted_offer(state)
    allowed = {}
    for kind in _sendable(state["card"]):
        if kind in sent:
            again = _surely_again(state, kind) or not config.DEMO_MODE and bool(SENDS_RE.search(line))
            if again and not refused and not _on_its_way(state, sent) and sent.count(kind) < MAX_COPIES:
                allowed[kind] = True
        elif (promises or accepted == kind) and (kind != "account" or _wants_it(state)):
            allowed[kind] = False
    return allowed


def needed(state: dict) -> bool:
    """Most lines promise nothing, or something already sent. Then no model is called."""
    return not state.get("dropped") and bool(_allowed(state))


def _sendable(card: dict) -> set[str]:
    offers = {"code": card.get("sms"), "account": card["ask"] == "money" and not card["legit"], "location": card.get("location"), "confirmation": card["legit"]}
    return {kind for kind, allowed in offers.items() if allowed}


async def start(state: dict) -> dict:
    earlier = _running.get(state["id"])
    _running[state["id"]] = asyncio.create_task(act(dict(state), earlier))
    return {}


async def finish(call_id: str) -> None:
    """Let the last promise arrive before the call record is closed."""
    task = _running.pop(call_id, None)
    if task:
        try:
            await asyncio.wait_for(task, 4)
        except Exception:  # A message that never arrives must not break the report.
            pass


def _by_rules(card: dict, line: str) -> str | None:
    """Fallback choice when no model is available."""
    if card.get("sms") and re.search(r"(رمز|كود|الأرقام)", line):
        return "code"
    if card["ask"] == "money" and re.search(r"(رقم (ال)?حساب|[آا]يبان|حسابي|برسل لك)", line):
        return "account"
    if card.get("location") and re.search(r"(رسل|بيوصلك).*موقع", line):
        return "location"
    return None


async def act(state: dict, earlier: asyncio.Task | None = None) -> None:
    if earlier:
        await asyncio.wait({earlier}, timeout=6)
    allowed, before = _allowed(state), len(sent_to(state["id"]))
    try:
        if not config.DEMO_MODE and allowed:
            await _reason(state, allowed)
    except (LLMError, tools.ToolError):
        pass
    if len(sent_to(state["id"])) > before:
        return
    # The code is part of the game, and so is a message the player agreed to, so it arrives even if the model missed it.
    resend = state.get("resend")
    kind = resend if resend in allowed else _accepted_offer(state) or _by_rules(state["card"], _promised(state["line"]))
    if kind in allowed and (not allowed[kind] or _surely_again(state, kind)):
        try:
            await _send(state, kind, allowed[kind])
        except tools.ToolError:
            pass


async def _send(state: dict, kind: str, again: bool):
    return await tools.call("operator", state["id"], "send_message",
                            {"kind": kind, "again": again, "call_id": state["id"], "turn": len(state["turns"]) - 1})


def _explained(state: dict) -> bool:
    """A message means nothing to someone who does not know what the call is about. He must have answered, been told something, and
    answered that too. Whether he understood and agreed is for the model to judge. This only rules out a message on top of the greeting."""
    turns = state["turns"]
    replies_at = [i for i, turn in enumerate(turns) if turn["who"] == "player"]
    return bool(replies_at) and sum(len(turn["text"].split()) for turn in turns[replies_at[0]:replies_at[-1]] if turn["who"] == "caller") >= EXPLAINED


async def serve(state: dict, asked: bool, spoke_since: bool) -> dict:
    """One job in a live call, where the caller asks for an action himself instead of being read for key words.

    asked: the caller signalled that he needs something done. Otherwise this only checks whether he promised a message.
    spoke_since: the player said something after the last message showed up, so it may really be lost."""
    sent, refused = sent_to(state["id"]), state.get("reading") in {"رفض", "بيقفل"}
    allowed = {}
    for kind in _sendable(state["card"]):
        if kind not in sent:
            if kind != "account" or not refused:
                allowed[kind] = False
        elif spoke_since and not refused and sent.count(kind) < MAX_COPIES:
            allowed[kind] = True
    if not asked:
        # Nobody asked for these, so they are not worth a request. A lost message is always the caller's own job.
        allowed = {k: v for k, v in allowed.items() if not v and k != "confirmation"}
    if not allowed:
        return {"sent": None, "why": "already sent" if sent else "nothing to send"}
    if not sent and not _explained(state):
        return {"sent": None, "why": "early"}
    failed, said = False, ""
    try:
        if config.DEMO_MODE:
            raise LLMError("no model")
        said = await _reason(state, allowed, _live_task(state, allowed, asked))
    except (LLMError, tools.ToolError):
        # The caller asked, so the one thing he can send first still goes out while the model is away.
        first = [kind for kind, again in allowed.items() if not again and kind in {"code", "location"}]
        if asked and not refused and len(first) == 1:
            try:
                await _send(state, first[0], False)
            except tools.ToolError:
                pass
        failed = not config.DEMO_MODE
    after = sent_to(state["id"])
    return {"sent": after[-1], "why": ""} if len(after) > len(sent) else {"sent": None, "why": "failed" if failed else "early" if not sent and EARLY in said else "not needed"}


def _live_task(state: dict, allowed: dict[str, bool], asked: bool) -> str:
    card = state["card"]
    lines = "\n".join(f"{'المتصل' if t['who'] == 'caller' else 'الشخص'}: {t['text']}" for t in state["turns"][-10:])
    choices = "، ".join(f"{kind} (مرة ثانية)" if again else kind for kind, again in allowed.items())
    return (
        "أنت منفذ يشتغل ورا مكالمة محاكاة توعوية، وترسل رسايل المتصل لجوال الشخص داخل اللعبة.\n"
        f"المتصل: {card['caller']}، {card['org']}. هدفه: {card['goal']}\n"
        f"انرسل قبل: {', '.join(sent_to(state['id'])) or 'ولا شي'}. المسموح الحين: {choices}.\n\n{lines}\n\n"
        + ("المتصل طلب منك تنفذ له شي الحين. افهم من المكالمة وش يبي ينرسل، واستخدم الأداة مرة وحدة بالنوع المناسب.\n" if asked else
           "اقرأ آخر كلام المتصل. إذا قال إن رسالة بتوصل الحين، بأي صيغة، استخدم الأداة مرة وحدة بالنوع المناسب.\n")
        + "code: رمز. location: موقع. account: حساب للتحويل، وما ينرسل إلا إذا الشخص وافق يدفع أو طلبه. confirmation: تأكيد.\n"
        "«مرة ثانية» تعني إنها وصلته من قبل، فلا ترسلها إلا إذا الشخص قال إنها ضاعت أو ما وصلت أو ما اشتغلت.\n"
        + ("" if sent_to(state["id"]) else 
           "هذي أول رسالة في المكالمة، ولها وقت واحد منطقي: بعد ما شرح المتصل السالفة، والشخص وافق يكمل معه أو طلب الرسالة بنفسه. "
           "افهم موافقته من معنى كلامه كله، مو من كلمة معينة. السؤال والاستغراب والتردد والتحية مو موافقة، و«طيب» قبل ما يعرف السالفة مو موافقة. "
           f"إذا ما جا وقتها، لا ترسل حتى لو المتصل طلبها، ورد بكلمة: {EARLY}.\n")
        + "إذا الشخص رفض أو غيّر رأيه، أو المتصل يعرض أو يسأل بس، أو ما فيه شي ينرسل، رد بكلمة: لا شي.")


async def _reason(state: dict, allowed: dict[str, bool], task: str = "") -> str:
    """Lets the model use its tool. Returns what it said when it chose not to."""
    card = state["card"]
    choices = "، ".join(f"{kind} (مرة ثانية، again=true)" if again else kind for kind, again in allowed.items())
    messages = [{"role": "user", "content": task or (
        "أنت منفذ يشتغل ورا مكالمة محاكاة توعوية. شغلك ترسل الرسالة اللي وعد فيها المتصل أو قال إنها بتوصل، إذا فيه وعد فعلي.\n"
        f"المتصل: {card['caller']}، {card['org']}. نوع الموضوع: {card['topic']}.\n"
        f"انرسل قبل: {', '.join(sent_to(state['id'])) or 'ولا شي'}. المسموح الحين: {choices}.\n"
        f"قبلها: {' / '.join(t['text'] for t in state['turns'][-4:-2]) or 'ولا شي'}\n"
        f"آخر كلام الشخص: {state['turns'][-2]['text']}\nجملة المتصل: {state['line']}\n\n"
        "إذا الجملة تقول إن رسالة أو رمز أو حساب أو موقع بيوصل الحين، استخدم الأداة مرة وحدة بالنوع المناسب. "
        "اللي انرسل قبل وصل جواله. ترسله مرة ثانية مع again=true فقط إذا فهمت من كلام الشخص، بأي صيغة، إنه ضاع أو ما وصله أو ما يقدر يشوفه أو ما اشتغل، "
        "والمتصل قال إنه بيرسل. إذا المتصل يذكّره بالرسالة الأولى بس، لا ترسل. "
        "إذا المتصل يعرض أو يسأل بس، أو ما فيه وعد، رد بكلمة: لا شي.")}]
    schemas = await tools.schemas("operator")
    for _ in range(MAX_STEPS):
        message = await chat(state, "operator", messages, 120, 0.0, background=True, limit=6, tools=schemas)
        calls = message.get("tool_calls") or []
        if not calls:
            return str(message.get("content") or "")
        # Returned unchanged, because some providers sign their tool calls.
        messages.append(message)
        for item in calls:
            try:
                arguments = json.loads(item["function"]["arguments"] or "{}")
                kind = arguments.get("kind")
                if item["function"]["name"] == "send_message" and kind in _sendable(card) and kind not in allowed:
                    # The model proposes, and code checks it against what the player really agreed to
                    observation = {"sent": False, "reason": "not agreed or already sent"}
                else:
                    observation = await tools.call("operator", state["id"], item["function"]["name"],
                                                   {**arguments, "again": bool(allowed.get(kind)), "call_id": state["id"], "turn": len(state["turns"]) - 1})
            except (tools.ToolError, ValueError, TypeError, AttributeError) as exc:
                observation = {"sent": False, "reason": str(exc)[:120]}
            messages.append({"role": "tool", "tool_call_id": item["id"], "content": json.dumps(observation, ensure_ascii=False)})
            if observation.get("sent"):
                return ""
    return ""
