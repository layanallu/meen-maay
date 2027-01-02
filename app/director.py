"""Keeps a call natural: a loose plan, a memory of what was said, and a reason to end. No minute limit, no fixed script."""

import re

from . import config, replies

ASKED_RE = {
    "code": re.compile(r"(رمز|كود|الأرقام)"), "id": re.compile(r"(هوية|هويتك|آيبان)"),
    "money": re.compile(r"(عربون|تحول|تحوّل|تحويل|حول |حوّل |ادفع|تدفع|تسدد|ترجع (لنا )?المبلغ)"), "none": re.compile(r"(?!)"),
}
# Naming the code is not asking for it. Only a demand counts as a push.
DEMAND_RE = re.compile(r"(محتاج|أحتاج|عطن|عطين|عطيه|اعط|أعط|تعطين|أرسله|ارسله|قل لي|قولي لي|اقرا|اقرأ|تحول|حول |حوّل )")
ASKED_AGAIN_RE = re.compile(r"(يقطع|تعيد|ما سمعت|ما فهمت عليك|وش قصدك|وش تقصد)")
NEEDED = {"code": 1, "id": 2, "money": 1, "none": 99}
SOFT_LIMIT, HARD_LIMIT = 11, 17  # Player replies, not minutes
HONEST_LIMIT = 5  # An honest caller has little to say and other calls to make

# How people in each line of work wrap up a call. Scammers copy the same manners, so politeness is never the clue.
OFFERS = {"company": "أي خدمة ثانية أو استفسار؟", "office": "عندك أي سؤال ثاني؟", "person": "تامر على شي ثاني؟"}
MANNERS = {"company": "اشكره وقل له إن معه التقييم بعد المكالمة، وودعه.", "office": "تمنى له التوفيق وودعه.",
           "person": "ودعه بكلمتين عاديات."}

CLOSINGS = {
    "got": "خلص اللي بينكم. رد على كلامه الأخير بكلمتين وودعه.",
    "refused": "رفض بوضوح. لا تقنعه ولا تعاتبه ولا تهدده. تقبلها وودعه.",
    "tired": "طلبت كذا مرة وما عطاك. لا تطلب مرة ثانية ولا تضغط. قل براحته وودعه.",
    "done": "ما يبي شي ثاني. لا تعيد الموضوع.",
    "bye": "هو ودّعك. إذا طلب شي أو علق على شي، رد عليه بكلمتين، وبعدها ودّعه.",
    "wrong": "الرقم غلط. اعتذر بكلمتين وودعه.",
    "long": "المكالمة طالت وما وصلتوا لشي. قل إنك مضطر تقفل وودعه.",
}
GENERIC = {"done": "تمام، اتفقنا. مع السلامة.", "bye": "العفو، مع السلامة.",
           "wrong": "معليش، يمكن الرقم غلط. مع السلامة.", "long": "معليش، لازم أقفل الحين. مع السلامة."}


def default_plan(card: dict) -> list[str]:
    """Used when the planner's model is off. The caller may reorder, skip or repeat steps."""
    if card["legit"]:
        return ["عرّف بنفسك وقل موضوعك كامل بجملة وحدة", "جاوب أسئلته إذا عنده", "اتفقوا على الخطوة الجاية واختم"]
    return ["عرّف بنفسك وموضوعك", "خله يقتنع بالسبب", card["goal"], "إذا اعترض، غيّر المدخل مرة وحدة"]


def absorb(state: dict, note: dict) -> dict:
    """Merge the watcher's reading of the previous reply: memory, drift and where the player stands."""
    memory = [*state.get("memory", [])]
    speaker = re.compile(r"\(?(المتصل|الشخص)( قال)?\)?:?|[()]")
    for fact in note["remember"]:
        words = set(speaker.sub(" ", fact).split())
        # Skip a fact that repeats a known one in slightly different words. Who said it does not make it new.
        if words and not any(len(words & set(speaker.sub(" ", old).split())) >= 0.6 * len(words) for old in memory):
            memory.append(fact)
    refused = {*state.get("refused", [])} | ({note["turn"]} if note["status"] == "refused" else set())
    return {"mood": note["mood"], "hint": note["hint"], "memory": memory[-10:], "refused": sorted(refused),
            "drift": state.get("drift", 0) + 1 if note["off_topic"] else 0, "finished": note["status"] == "finished"}


def direct(state: dict, text: str, gained: bool, meaning: str | None = None) -> dict:
    """Return the running counts and, when the call is really over, why.

    The meaning comes from the model that read the reply. Without it, word rules guess.
    """
    known = meaning is not None
    refuses = meaning == "رفض" if known else replies.refuses(text)
    leaves = meaning == "بيقفل" if known else replies.leaves(text)
    card, turn = state["card"], len(state["turns"])
    asked = bool(ASKED_RE[card["ask"]].search(" ".join(t["text"] for t in state["turns"][1:] if t["who"] == "caller")))
    count = sum(t["who"] == "player" for t in state["turns"]) + 1
    clean = text.strip(" .،!؟")
    gains = state.get("gains", 0) + gained
    refused = {*state.get("refused", [])} | ({turn} if refuses else set())
    # An honest caller asks if there is anything else before leaving, and only then says goodbye.
    offered = state.get("offered", False)
    settled = meaning == "وافق" if known else replies.agrees(text)
    satisfied = "؟" not in text and bool(settled or replies.NOTHING_RE.match(clean) or replies.THANKS_RE.match(clean)
                                         or leaves or refuses)
    offer = False
    # A few words of thanks close an honest call even when one of them was misheard.
    thanked = not known and card["legit"] and count > 2 and "؟" not in text and len(clean.split()) <= 4 and bool(replies.THANKED_RE.search(text))
    # Asking again and again without an answer: a real person would give up.
    pushes = sum(bool(ASKED_RE[card["ask"]].search(t["text"]) and (card["ask"] == "id" or DEMAND_RE.search(t["text"])))
                 for t in state["turns"][1:] if t["who"] == "caller")
    # Someone who still asks or argues is still a chance, so no scammer hangs up on them.
    engaged = bool(replies.QUESTION_RE.search(text)) or meaning == "يسأل" or len(clean.split()) >= 7
    tired = not card["legit"] and not state.get("resend") and not engaged and not settled and not re.search(r"\d", text) and pushes >= (3 if refused else 5)
    wrong = state.get("wrong", 0) + (meaning == "غلطان" if known else bool(replies.WRONG_RE.search(text)))

    leaving = leaves if known else bool(leaves or replies.THANKS_RE.match(clean) and count > 1 or thanked)
    # Someone who asks a question while leaving gets an answer first. A scammer also tries once more, unless he was refused.
    # Speech recognition invents a lone "thanks" out of noise, so one that was barely heard never ends a scammer's call.
    faint = bool(state.get("unclear") and replies.THANKS_RE.match(clean)) and not refuses
    hold = leaving and not state.get("held") and (
        "؟" in text or not card["legit"] and (faint or not refused and gains < NEEDED[card["ask"]]))

    # Some honest callers, such as a salesman, may try once more.
    persistent = any("حاول مرة" in move for move in card["moves"])
    closing = None
    got = gains >= NEEDED[card["ask"]]
    # A person confirms first, then says goodbye once the other side answers.
    confirm = got and not state.get("confirmed") and not leaving and not config.DEMO_MODE
    if got and not confirm:
        closing = "got"
    elif confirm:
        pass
    elif card["legit"] and offered and satisfied:
        closing = "done"
    elif leaving and not hold:
        closing = "bye"
    elif wrong >= 2:
        closing = "wrong"
    elif turn in refused and len(refused) >= (1 if card["legit"] and not persistent else 2) and (asked or card["legit"] or len(refused) > 2):
        closing = "refused"
    elif tired:
        closing = "tired"
    elif card["legit"] and settled and count >= (3 if card.get("quick") or state.get("finished") else 4):
        offer, closing = not offered, "done" if offered else None
    elif count >= HARD_LIMIT:
        closing = "long"
    # One rule for every ending: nobody hangs up on a question, unless the other side is leaving or the call never ends.
    asking = meaning == "يسأل" if known else bool(replies.QUESTION_RE.search(text))
    if asking and closing not in {"bye", "wrong"} and count < HARD_LIMIT + 4:
        closing = None
    return {"closing": closing, "gains": gains, "refused": sorted(refused), "wrong": wrong,
            "offer": offer, "offered": offered or offer, "hold": hold, "held": state.get("held", False) or hold,
            "confirm": confirm, "confirmed": state.get("confirmed", False) or confirm}


def may_stay(state: dict) -> bool:
    """Whether the caller may overrule this ending. Limited, so a call cannot go on forever."""
    return state.get("closing") not in {None, "long"} and state.get("stays", 0) < 3


def just_asked(state: dict) -> bool:
    """The previous line already pushed, and the player neither agreed nor gave anything."""
    if state["card"]["legit"] or state.get("gains") or state.get("confirm"):
        return False
    caller = [t["text"] for t in state["turns"] if t["who"] == "caller"]
    text = state["turns"][-1]["text"]
    return (len(caller) > 1 and bool(ASKED_RE[state["card"]["ask"]].search(caller[-1]) and DEMAND_RE.search(caller[-1]))
            and not (state["reading"] in {"وافق", "بيدفع"} if state.get("reading") else replies.agrees(text))
            and not re.search(r"(أعطيك|اعطيك|وصلني|وصل الرمز|لقيته)", text))


def note(state: dict) -> str:
    """What the caller should keep in mind for this one line."""
    if state.get("closing"):
        manners = MANNERS[state["card"].get("style", "person")] if state["closing"] in {"done", "got"} else ""
        return (f"\n\nهذي آخر جملة لك في المكالمة. {CLOSINGS[state['closing']]} {manners}\n"
                "جملة وحدة قصيرة، بدون أي سؤال أو طلب، وتنتهي بوداع."
                + ("\nاقرأ آخر كلامه مرة ثانية قبل ما تودع. إذا واضح إنه لسا يكلمك أو ينتظر رد، فلا تقفل بوجهه: "
                   "اكتب [كمّل] قبل ردك، ورد عليه عادي بدون وداع." if may_stay(state) else ""))
    parts = ["\n\nخطتك، وهي مرنة: قدّم وأخّر فيها حسب كلامه، والأولوية دايم إنك ترد على اللي قاله.\n"
             + "\n".join(f"- {step}" for step in state.get("plan") or default_plan(state["card"]))]
    if state.get("memory"):
        parts.append("أشياء انقالت في المكالمة، لا تنساها ولا تناقضها:\n" + "\n".join(f"- {m}" for m in state["memory"]))
    asked = [q.strip() for t in state["turns"] if t["who"] == "caller" for q in re.findall(r"[^.؟!]+؟", t["text"])][1:]
    if asked and not state.get("offer") and not state.get("confirm"):
        parts.append("سألته هذي من قبل. لا تعيدها ولا تعيد معناها، وإذا ما جاوبك عدّها موافقة أو خلها:\n" + "\n".join(f"- {q}" for q in asked[-4:]))
    said = [t["text"] for t in state["turns"] if t["who"] == "caller"][1:]
    # Small models lean on the same figures and excuses in every reply, which no person does.
    spent = sorted({n for n in re.findall(r"\d[\d,]*", " ".join(said)) if sum(n in line for line in said) >= 2})
    if spent:
        parts.append(f"كررت هالأرقام كفاية، لا تذكرها إلا إذا سألك عنها: {'، '.join(spent)}.")
    if just_asked(state) and not state.get("wrong_code"):
        parts.append("توك طلبت طلبك في ردك اللي قبل. لا تطلبه في هذا الرد. جاوبه أو طمّنه أو علّق على كلامه، وخل الطلب للي بعده.")
    if state.get("resend"):
        parts.append(("عطاك رقم غلط كذا مرة. قل له إنك ترسل له رمز جديد الحين، ويقراه من الرسالة الجديدة." if state.get("wrong_code") else
                      "يقول إن الرسالة ضاعت أو ما وصلته. لا تشك فيه، قل له بكلام عادي إنك ترسل له وحدة جديدة الحين.")
                     + " لا تطلب منه شي ثاني في هذا الرد.")
    elif state.get("wrong_code"):
        parts.append("الرقم اللي عطاك ما مشى معك. قل له بكلام عادي إنه ما اشتغل، واطلب يقراه مرة ثانية من الرسالة. أنت ما تعرف الرقم الصح."
                     if state["wrong_code"] == 1 else "عطاك رقم غلط مرة ثانية، وصرت تحس إنه يلعب عليك. قلها بأسلوبك.")
    if state.get("can_resend") and not state.get("resend") and not state.get("wrong_code"):
        parts.append("إذا فهمت من كلامه إن رسالتك ضاعت أو ما وصلته أو ما يقدر يشوفها، قل له إنك ترسل له وحدة ثانية. غير كذا لا تعرضها.")
    if len(said) and ASKED_AGAIN_RE.search(said[-1]):
        # Nobody asks "what did you say?" three times in a row
        parts.append("توك طلبت منه يعيد. لا تطلبها مرة ثانية حتى لو كلامه مو واضح. خمن قصده، أو كمّل موضوعك من عندك.")
    elif state.get("unclear"):
        parts.append("كلامه الأخير وصل متقطع مرة ثانية. إذا ما ركب على الموضوع، خمن أقرب معنى واسأله عنه بسؤال قصير، زي «قصدك كذا؟». "
                     "لا تعيد كلامك عن الصوت، ولا ترجع لعرضك ولا طلبك في هذا الرد."
                     if any(ASKED_AGAIN_RE.search(line) for line in said) else
                     "كلامه الأخير وصل متقطع. إذا ما ركب على الموضوع، قل إن الصوت يقطع واسأله يعيد، بجملة وحدة قصيرة وبس. "
                     "لا تخمن، ولا ترجع لعرضك ولا طلبك في هذا الرد.")
    if state.get("offer"):
        parts.append("خلص موضوعك. رد على كلامه بكلمتين، واسأله إذا يبي شي ثاني زي ما تقوله في شغلك: "
                     f"«{OFFERS[state['card'].get('style', 'person')]}». لا تودع للحين.")
    if state.get("confirm"):
        parts.append("أخذت اللي تبيه. أكد له بكلام عادي إنه تم أو وصلك، وقل وش بيصير بعدها. لا تطلب شي ثاني، ولا تودع للحين.")
    if state.get("hold"):
        parts.append("يبي يقفل. جاوب سؤاله إذا سأل، وقل أهم شي عندك بجملة وحدة قصيرة. ما توقفه إلا هالمرة.")
    if state.get("drift", 0) >= 2:
        parts.append("سولفتوا برا الموضوع كذا مرة. جاوبه بكلمة وارجع لموضوعك.")
    if sum(t["who"] == "player" for t in state["turns"]) >= (HONEST_LIMIT if state["card"]["legit"] else SOFT_LIMIT):
        parts.append("المكالمة طولت شوي. لا تفتح موضوع ولا تفصيل جديد، وقرّب للنهاية بشكل طبيعي.")
    return "\n\n".join(parts)


def scripted_ending(state: dict) -> str:
    if state["closing"] == "done" and state["card"].get("style") == "company":
        return "شكرًا لك، ومعك التقييم. مع السلامة."
    if state["closing"] == "tired":
        return state["card"]["endings"].get("refused") or GENERIC["long"]
    return state["card"]["endings"].get(state["closing"]) or GENERIC[state["closing"]]


def is_goodbye(line: str) -> bool:
    """A farewell at the very end. "بقفل الطلب" closes a ticket, not the call."""
    return bool(re.search(replies.FAREWELL_RE.pattern + r"\s*$", line))
