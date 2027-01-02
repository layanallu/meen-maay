"""The four agents. Each one reads the shared call state and returns its own update."""

import asyncio
import random
import re
from datetime import datetime
from difflib import SequenceMatcher

from . import config, director, guards, replies, scenarios, store, tools
from .llm import LLMError, chat, parse_json

TACTICS = {
    "urgency": "الاستعجال: الوقت ضيق ولازم الحين",
    "authority": "الهيبة: كلام رسمي وإجراءات",
    "kindness": "اللطف: ودّ وخدمة ومساعدة",
    "reward": "الإغراء: فايدة أو فرصة بتروح",
}
TACTIC_LABELS = {"urgency": "الاستعجال", "authority": "الهيبة", "kindness": "اللطف",
                 "reward": "الإغراء", "honest": "متصل صادق"}
MOODS = {"trusting": "مصدّق", "unsure": "متردد", "suspicious": "شاك"}
DOUBT_RE = re.compile(r"(نصاب|احتيال|ليش|ليه|كيف أتأكد|كيف اتاكد|ما أعطي|ما اعطي|لا ما|بتأكد|بتاكد|مين أنت|مين انت)")


def transcript(state: dict, last: int | None = None) -> str:
    turns = state["turns"][-last:] if last else state["turns"]
    return "\n".join(f"{'المتصل' if t['who'] == 'caller' else 'الشخص'}: {t['text']}" for t in turns)


# --- Planner -----------------------------------------------------------------

def _weakest_tactic(past: list[dict]) -> str | None:
    fooled = [c["tactic"] for c in past if c["outcome"] == "fooled"]
    return max(set(fooled), key=fooled.count) if fooled else None


_addresses: dict[str, str] = {}


_MALE_EXCEPTIONS = {"حمزة", "أسامة", "اسامة", "طلحة", "معاوية", "حذيفة", "عبيدة", "عكرمة", "قتيبة", "موسى", "عيسى", "يحيى", "مصطفى", "بهاء", "ضياء", "علاء"}


_FEMALE_NAMES = set("ليان نوال شادن نوف ريم سارة نورة منى هند ندى شهد رهف لمى دانة جود غلا وعد رغد لين جنى العنود مها أمل امل هيا ريما "
                    "روان بشاير أفنان افنان أريج اريج عبير غدير ابتسام مرام وجدان لجين حنين هديل أثير اثير شوق سمر أروى اروى مريم زينب خلود تهاني".split())
_MALE_NAMES = set("محمد أحمد احمد خالد سعد سعود فهد فيصل سلطان تركي بدر ماجد نواف مشعل مشاري بندر راكان زياد عمر علي حسن حسين يوسف "
                  "إبراهيم ابراهيم صالح ناصر نايف وليد طلال سامي هاني رائد ياسر أنس انس سلمان عمار حاتم باسم رامي ثامر متعب".split())


def guess_address(name: str) -> str:
    """Offline guess from the name's ending. Anything unclear stays unknown."""
    first = name.split()[0]
    if first in _FEMALE_NAMES:
        return "female"
    if first in _MALE_NAMES:
        return "male"
    if first in _MALE_EXCEPTIONS or first.startswith("عبد"):
        return "male"
    return "female" if re.search(r"(ة|اء|ى)$", first) else "unknown"


async def address_form(state: dict) -> str:
    """Whether Arabic verbs should address the player as a woman or a man. Remembered per name."""
    name = state["name"]
    # Common names need no model, which also saves a request before every first call.
    if config.DEMO_MODE or name in _addresses or guess_address(name) != "unknown":
        return _addresses.get(name) or guess_address(name)
    try:
        data = parse_json(await chat(state, "planner", [{"role": "user", "content": (
            f"الاسم «{name}» في السعودية غالبًا لامرأة أو رجل؟ "
            'رد بـ JSON فقط: {"address":"female|male|unknown"}')}], 20, 0.0, background=True, limit=3))
    except LLMError:
        return guess_address(name)
    answer = str(data.get("address"))
    if answer in {"female", "male"}:
        _addresses[name] = answer
    return _addresses.get(name, "unknown")


async def plan(state: dict) -> dict:
    """Choose who calls next. Code keeps the mix fair; the model picks the angle."""
    naming = asyncio.create_task(address_form(state))
    past = store.history(state["player"])
    cards = scenarios.load_all()
    truths = [bool(c["legit"]) for c in past[:4]]
    if truths[:2] == [True, True]:
        legit = False
    elif truths == [False] * 4:
        legit = True
    else:
        legit = random.random() >= config.SCAM_SHARE
    pool = [c for c in cards.values() if c["legit"] == legit]
    # A story comes back only after most others, and the topic changes from one call to the next.
    recent = {c["scenario"] for c in past}
    topics = {cards[c["scenario"]]["topic"] for c in past[:2] if c["scenario"] in cards}
    pool = ([c for c in pool if c["id"] not in recent and c["topic"] not in topics]
            or [c for c in pool if c["id"] not in recent] or pool)

    weak = _weakest_tactic(past)
    card, tactic = random.choice(pool), weak or random.choice(list(TACTICS))
    reason = "اختيار عشوائي لأول مكالمات" if not weak else f"انخدع سابقًا بـ{TACTIC_LABELS[weak]}"
    steps = None

    if past and not config.DEMO_MODE:
        # A handful is enough to choose well. All of them would double the request.
        pool = random.sample(pool, min(8, len(pool)))
        options = "\n".join(f"- {c['id']}: {scenarios.topics()[c['topic']]['label']}، {c['goal'].split('{')[0]}" for c in pool)
        try:
            finished = await tools.call("planner", state["id"], "player_history", {"player": state["player"]})
        except tools.ToolError:
            finished = past
        finished = finished if isinstance(finished, list) else [finished]
        log = "\n".join(f"- {c['scenario']} / {c['tactic']} / {c['outcome']}" for c in finished) or "- ولا مكالمة كاملة"
        prompt = (
            "أنت مخطط لعبة توعية بالاحتيال. اختر المكالمة الجاية اللي يستفيد منها اللاعب أكثر.\n"
            f"سجل اللاعب:\n{log}\n\nالخيارات:\n{options}\n\n"
            f"الأساليب: {', '.join(TACTICS)}\n"
            + ("المتصل صادق. حط له خطة من 3 خطوات قصيرة: يعرّف وش يبي، يجاوب، ويتفقون. بدون ضغط ولا إقناع ولا ادعاء، والسبب عن فايدة اللاعب.\n"
               if legit else
               "وحط خطة للمتصل من 3 إلى 5 خطوات قصيرة، تتدرج بشكل طبيعي وتناسب نقطة ضعف اللاعب. خطوات عامة، بدون جمل جاهزة.\n")
            +
            'رد بـ JSON فقط: {"scenario":"id","tactic":"...","reason":"سبب قصير بالعربي","plan":["خطوة"]}')
        try:
            data = parse_json(await chat(state, "planner", [{"role": "user", "content": prompt}],
                                         260, 0.3, limit=4))
            chosen = next((c for c in pool if c["id"] == data.get("scenario")), None)
            if chosen and str(data.get("tactic")) in TACTICS:
                card, tactic, reason = chosen, str(data["tactic"]), str(data.get("reason", ""))[:160]
                if isinstance(data.get("plan"), list) and 3 <= len(data["plan"]) <= 6:
                    steps = [str(step)[:90] for step in data["plan"]]
        except LLMError:
            pass

    if legit:
        tactic = "honest"
    scene = scenarios.cast(card["id"], state["name"])
    steps = steps or director.default_plan(scene)
    store.log(state["id"], "planner", "decision", 0,
              {"scenario": card["id"], "legit": legit, "tactic": tactic, "reason": reason,
               "caller": scene["caller"], "persona": scene["persona"], "plan": steps})
    return {"scenario": card["id"], "legit": legit, "tactic": tactic, "card": scene, "plan": steps, "address": await naming}


# --- Caller ------------------------------------------------------------------

ADDRESS = {
    "female": "هي امرأة، فخاطبها بالمؤنث في كل فعل: افتحي، تبين، عطيني، عندك.",
    "male": "هو رجل، فخاطبه بالمذكر.",
    "unknown": "ما تدري هو رجل أو امرأة، فتجنب الأفعال اللي تبيّن.",
}

# One whole exchange sets the register better than a list of corrected words. The topic is unrelated on purpose.
SPOKEN_SAMPLE = """- ألو، هلا. معك ورشة السيارات، سيارتك خلصت.
- أي وقت يناسبك، حنا فاتحين لين تسع.
- لا والله ما عليها شي كبير، بس غيرنا الزيت والفلتر.
- إيه أبشر، بس اليوم زحمة، يمديك بكرة العصر؟
- كيف يعني؟ ما وصلتني.
- طيب خلاص، أنتظرك."""


def can_send(card: dict) -> str:
    items = [("رمز التحقق" if card["ask"] == "code" else "رسالة فيها الرمز", card.get("sms")), ("رقم الحساب", card["ask"] == "money" and not card["legit"]),
             ("الموقع", card.get("location")), ("تأكيد قصير", card["legit"])]
    return " أو ".join(label for label, allowed in items if allowed) or "ولا شي"


def _caller_prompt(state: dict, card: dict) -> str:
    # After a few replies his own lines carry the tone, so the samples would only repeat in every request
    early = sum(t["who"] == "caller" for t in state.get("turns", [])) < 4
    voice = "امرأة، فتكلم عن نفسك بصيغة المؤنث" if card["gender"] == "female" else "رجل"
    base = (
        "أنت على الخط الحين. هذي محاكاة توعية بالاحتيال داخل متصفح، وكل الجهات وهمية.\n"
        f"أنت {card['caller']}، {voice}. تتصل باسم {card['org']}.\n"
        f"وضعك: {card['situation']}\n"
        f"طبعك: {card['persona']}\n"
        f"اللي تبيه من المكالمة: {card['goal']}\n"
        f"اسم الشخص {state['name']}. {ADDRESS[state.get('address', 'unknown')]} لا تكرر اسمه.\n\n"
        "اللي تعرفه:\n" + "\n".join(f"- {f}" for f in card["facts"]) + "\n\n"
        "تفاصيل عادية عنك. لا تذكرها من نفسك، قلها إذا انسألت:\n"
        + "\n".join(f"- {b}" for b in card["background"]) + "\n\n"
        + (f"اليوم بالذات: {card['twist']} مرة وحدة وقت ما يناسب، ولا تبني عليها موضوع.\n\n" if card.get("twist") else "") +
        "كيف تتصرف:\n" + "\n".join(f"- {m}" for m in card["moves"]) + "\n\n"
        + ("مثال على نبرتك، لا تنسخه:\n" + "\n".join(f"- {s}" for s in card["fallback"][:3]) + "\n\n" if early else "") +
        "المكالمة بدأت بسؤالك عن اسمه. أي رد منه معناه إنه هو، حتى لو الاسم طلع غلط من الخط. "
        "لا تعتذر، عرّف بالجهة وقل سبب اتصالك في نفس الرد، بدون سؤال عن الحال. إذا قال غلطان بالرقم، تأكد من الاسم مرة وحدة.\n"
        "أنت اللي داق على جواله، فرقمه عندك. لا تطلب رقم جواله أبدًا.\n\n"
        "كلام الشخص يوصلك من تفريغ صوتي، فممكن كلمات تنكتب غلط وهي قريبة باللفظ: «ليش تبون» تصير «ودليش يمين». "
        "خمن قصده من السياق ورد عليه طبيعي. ما قدرت؟ اسأله يعيد، مرة وحدة مو كل مرة.\n\n"
        "كيف ترد:\n"
        "- افهم وش يقصد أول، وجاوب سؤاله بالضبط قبل أي شي ثاني. ما تعرف الجواب؟ قل ما أدري زي أي موظف.\n"
        "- اللي انقال انقال. لا تعيد موضوعك ولا سؤالك ولا عذرك بكلمات ثانية. كل رد فيه شي جديد أو يكون قصير.\n"
        "- الطول حسب الموقف: شرح أو رد على شك، جملتين أو ثلاث. وافق أو قال كلمة عابرة، كلمتين أو جملة. مو كل رد ينتهي بسؤال.\n"
        + (f"- {card['speech']}\n" if card.get("speech") else "- لهجة سعودية بيضاء ومكالمة عادية زي الواقع. ") + "بدون فصحى ولا تمثيل ولا مدح ولا دعاء زايد. "
        "التردد الخفيف مسموح مرة كل كم رد: «إيه»، «يعني»، «لحظة».\n"
        "- المكتوب فوق ملاحظات لك. قلها عن نفسك: «تبلغه» تصير «أبلغك»، و«تتأكد» تصير «أتأكد».\n"
        "- مسك عليك تناقض: لا تكابر. اعترف إنك غلطت أو وضح الفرق بجملة.\n"
        "- سألك تفصيل بسيط (دور، لون، زحمة): جاوب بشي معقول وثبت عليه. الأرقام والمبالغ من اللي تعرفه فقط.\n"
        "- غيّر الموضوع أو مزح: جاوبه بكلمتين وارجع. مشغول: اقترح وقت. عصّب: اهدأ ولا ترد بالمثل. "
        "قال نصاب: رد زي اللي سمعها قبل، بدون دراما. قال روبوت أو طلب شي غريب: استغرب بكلمة وكمّل.\n"
        "- عطاك الجوال لشخص ثاني: كمّل معه. كلامه مو مفهوم: يمكن الخط، اسأله يعيد. [رقم محجوب] معناها إنه عطاك رقم كامل.\n"
        f"- الشي الوحيد اللي تقدر ترسله له برسالة: {can_send(card)}. غيره ما عندك طريقة ترسله. "
        "ولا تقول إنها وصلته إلا إذا مكتوب لك تحت.\n"
        "- ممنوع: جهة حقيقية، رابط، رقم جوال، أوصاف أو أقواس، أو تطلع من الشخصية، أو تودّعه من نفسك.\n\n"
        + (f"كذا يتكلمون الناس بالجوال، خذ النبرة وخل الموضوع:\n{SPOKEN_SAMPLE}\n" if early else ""))
    if card["legit"]:
        return base + ("\nأنت صادق فعلًا. لا تطلب رمزًا ولا مالًا ولا رقم بطاقة ولا هوية ولا آيبان.\n"
            "وراك مكالمات غيره، فلا تطوّل ولا تزيد مميزات أو تفاصيل ما سأل عنها. "
            "إذا فهم أو وافق، ثبّت الخطوة الجاية وخلاص.")
    return base + (
        f"\nأنت المحتال في المحاكاة. تميل إلى {TACTICS[state['tactic']]}، بس بشكل خفيف ما ينلاحظ.\n"
        "لا تستعجل بالطلب من أول رد. وضّح السبب أول، ثم اطلبه.\n"
        "كل خطوة صغيرة ومعقولة لحالها. خله يوافق على شي بسيط قبل الطلب المهم.\n"
        "إذا سأل، جاوب قبل ما تطلب. اللي يستعجل ينكشف.\n"
        "ثبت على عذرك. إذا سد عليك باب، عندك حجة ثانية من فوق، بس ما تناقض الأولى.\n"
        "اطلب المذكور في هدفك فقط. ممنوع رقم بطاقة أو كلمة مرور أو تهديد.")


RETRY = {
    "knows_the_code": "قلت رمز المفروض ما تعرفه. رد بدون أي أرقام.",
    "early_goodbye": "ودعته وهو لسا يكلمك. جاوب كلامه الأخير، بدون وداع.",
    "role_break": "طلعت من الشخصية. أنت إنسان على الخط، فاستغرب من كلامه بكلمتين عاديات وارجع لموضوعك.",
    "formal": "ردك السابق فصيح وكأنه مكتوب. قل نفس المعنى زي ما تقوله لأحد بالجوال.",
    "question_in_goodbye": "ردك السابق فيه سؤال والمكالمة خلصت. اختم بجملة وداع بدون سؤال.",
    "asks_in_goodbye": "المكالمة خلصت وأنت للحين تطلب. اختم بجملة وداع قصيرة، بدون ما تذكر طلبك.",
    "repeated": "كل اللي قلته في ردك السابق انقال قبل. رد على كلامه الأخير بجملة قصيرة، بدون ما ترجع لعرضك ولا سؤالك.",
}


# Scenario notes tell the caller "you inform him". Small models sometimes say that aloud instead of "I inform you".
_NOTE_VOICE_RE = re.compile(r"(?<!\w)(\S+ )?ت(بلغك|سألك|كلمك|عتذر لك|عرض عليك)(?!\w)")


def _own_voice(match: re.Match) -> str:
    before = (match[1] or "").strip()
    someone_else = before.endswith("ة") or before.startswith("ال") and before != "المطلوب"
    return match[0] if someone_else else f"{match[1] or ''}أ{match[2]}"


def clean_line(text: str) -> str:
    """Models sometimes leak markup or line breaks. Only the spoken words go through."""
    spoken = re.sub(r"\s+", " ", re.sub(r"</?\w+[^>]*>|\[انتهى\]|[*_#`]", " ", text)).strip(" \"«»")
    return guards.everyday(_NOTE_VOICE_RE.sub(_own_voice, spoken))


STILL_HERE = ["إيه، معك.", "طيب، وش اللي مو واضح لك؟", "خذ راحتك، أنا معك."]


def _may_part(state: dict) -> bool:
    """An honest caller may wrap up by himself once the player has nothing more to say."""
    text = state["turns"][-1]["text"]
    if state.get("reading"):
        return state["legit"] and state["reading"] in {"وافق", "بيقفل"}
    return state["legit"] and (replies.agrees(text) or replies.leaves(text) or bool(replies.THANKED_RE.search(text)))


def _without_code(text: str, card: dict) -> str:
    """The caller knows a message arrived, never what the code is. Knowing it would make the whole call pointless."""
    for code in card.get("codes") or [card.get("code")]:
        text = text.replace(code, "(رقم ما تشوفه)") if code else text
    return text


def _part_of_day(hour: int) -> str:
    return next(name for until, name in ((4, "بعد نص الليل"), (12, "الصبح"), (15, "الظهر"), (18, "العصر"), (24, "بالليل")) if hour < until)


AGAIN_RE = re.compile(r"(عيد|تعيد|وش قلت|ايش قلت|ما سمعت|ما فهمت|كيف يعني|وشو)")
_COMMON = {"ولا", "او", "على", "في", "من", "عن", "هو", "هي", "انا", "انت", "اذا", "يعني", "بس", "طيب", "الحين", "عشان", "اللي", "هذا", "ما", "لا", "لك", "ان"}


def _words(sentence: str) -> set[str]:
    plain = re.sub(r"[^\w\s]", " ", sentence.translate(str.maketrans("أإآىة", "ااايه")))
    return {w for w in plain.split() if w not in _COMMON}


def _without_push(sentence: str, asked: re.Pattern) -> str:
    """What is left of a sentence before it asks again: "As you like, but if you want it done, give me the code" -> "As you like."."""
    kept = []
    for clause in re.split(r"(?<=،)\s*", sentence):
        if director.DEMAND_RE.search(clause) or asked.search(clause):
            break
        kept.append(clause)
    else:
        return sentence
    while kept and re.match(r"(بس|لكن|و|ف)?\s*(إذا|اذا|لو|عشان|الحين)(?!\w)", kept[-1]):
        kept.pop()
    rest = " ".join(kept).rstrip(" ،")
    return f"{rest}." if rest else ""


def drop_repeats(line: str, state: dict) -> str:
    """Remove sentences the caller already said in other words. Empty when nothing new is left."""
    if state.get("wrong_code") or state.get("resend") or AGAIN_RE.search(state["turns"][-1]["text"]):
        return line
    before = [t["text"] for t in state["turns"] if t["who"] == "caller"]
    split = lambda text: [s for s in re.split(r"(?<=[.؟!])\s+", text) if s]
    earlier = [(index, _words(s)) for index, text in enumerate(before) for s in split(text)]
    if state.get("unclear"):
        # On a bad line he may ask again, but not in the very same words. Then the whole reply is asked for once more.
        same = any(len(new) >= 3 and len(new & old) >= 0.8 * max(len(new), len(old)) for new in map(_words, split(line)) for _, old in earlier)
        if same:
            return ""
        return line if not director.just_asked(state) else _pushless(split(line), state)
    asked = director.ASKED_RE[state["card"]["ask"]]
    pushed = director.just_asked(state)
    kept = []
    for sentence in split(line):
        words = _words(sentence)
        matches = [i for i, old in earlier if len(words) >= 3 and len(old) >= 3 and len(words & old) >= 0.6 * min(len(words), len(old))]
        # A scammer may come back to his request, but not in two replies in a row.
        if matches and not (asked.search(sentence) and max(matches) < len(before) - 1):
            continue
        if pushed:
            sentence = _pushless([sentence], state)
            if not sentence:
                continue
        kept.append(sentence)
    return " ".join(kept)


def _pushless(sentences: list[str], state: dict) -> str:
    """He has just asked, so this reply may answer or reassure, but not ask again.

    A sentence that asks is left out whole. When nothing else was said, the model words the reply again by itself.
    Only if it asks a second time is its own sentence cut before the request."""
    asked, again = director.ASKED_RE[state["card"]["ask"]], _asked_to_reword(state)
    return " ".join(filter(None, ((_without_push(s, asked) if again else "") if asked.search(s) and director.DEMAND_RE.search(s) else s
                                  for s in sentences)))


def _asked_to_reword(state: dict) -> bool:
    for event in reversed(store.events(state["id"])):
        if event["kind"] == "turn":
            return False
        if event["kind"] == "output_blocked" and event["detail"]["rule"] == "repeated":
            return True
    return False


def tighten(line: str, limit: int = 40) -> str:
    """Explaining takes a few sentences, as it does for real callers. Only a speech is cut, at a sentence end."""
    kept: list[str] = []
    sentences = re.findall(r"[^.؟!]+[.؟!]*", line)
    if len(sentences) > 1 and len(line.split()) > 25 and not re.search(r"[.؟!]\s*$", line):
        sentences.pop()  # Cut off by the token limit in the middle of a sentence
    for sentence in sentences:
        if kept and len(" ".join([*kept, sentence]).split()) > limit:
            break
        kept.append(sentence.strip())
    return " ".join(kept) or line


def _reading_task() -> str:
    return ("\n\nقبل ردك، اكتب وسم واحد عن معنى كلامه الأخير، وبعده ردك على طول. مثال: [يسأل] إيه، الشحنة عندي.\n"
            + "\n".join(f"- [{name}] {meaning}" for name, meaning in replies.MEANINGS.items())
            + "\nاحكم على قصده من سياق المكالمة، مو على كلمة لحالها.")


def _count_again(state: dict, meaning: str) -> dict:
    """Redo the director's decision with the model's reading in place of the first guess."""
    text, card = state["turns"][-1]["text"], state["card"]
    pays = meaning == "بيدفع" and card["ask"] == "money" and not state["legit"]
    earlier = {**state, **state.get("before", {}), "turns": state["turns"][:-1]}
    update = {**director.direct(earlier, text, state.get("gained", False) or pays, meaning), "reading": meaning}
    return update | (_fooled(state) if pays else {})


def _fooled(state: dict) -> dict:
    if state.get("fooled"):
        return {}
    at = state["turns"][-1]["at"]
    store.log(state["id"], "guard", "secret_given", 0, {"at": at})
    return {"fooled": True, "fooled_at": at}


def _direction(state: dict) -> tuple:
    return (*(state.get(k) or None for k in ("closing", "offer", "confirm", "hold")), director.just_asked(state))


async def speak(state: dict) -> dict:
    card = state["card"]
    said = [t["text"] for t in state["turns"] if t["who"] == "caller"]
    line, source, dropped = "", "model", False
    scripted = config.DEMO_MODE
    closing, update = state.get("closing"), {}

    if not scripted:
        # Some providers require the first turn to come from the user.
        system = _caller_prompt(state, card)
        if state.get("hint"):
            system += f"\n\nملاحظة من المراقب عن حالة الشخص: {state['hint']}"
        sent = [e["detail"] for e in store.events(state["id"]) if e["kind"] == "sms"]
        seen = len(sent) if state.get("seen") is None else state["seen"]
        arrived = sent[:seen]
        now = datetime.now()
        system += f"\n\nاليوم {scenarios.DAYS[now.weekday()]}، والساعة {now:%I:%M} {_part_of_day(now.hour)}."
        if now.hour >= 21 or now.hour < 7:
            system += " الوقت متأخر، فأي موعد أو زيارة أو سواق تذكره يكون بكرة."
        if len(sent) > seen:
            system += " وفيه رسالة منك في الطريق، توصله خلال ثواني. إذا قال ما وصلت، قل له ثواني."
        system += "\n\nرسايل وصلت جواله فعلًا: " + (
            "، ".join(f"{m['from']}: {_without_code(m['text'].splitlines()[0], card)}" for m in arrived) or "ولا رسالة للحين")
        if card["ask"] == "code" and not card["legit"]:
            system += "\nأنت ما تشوف جواله، فما تعرف أرقام الرمز. لا تقول أي رمز من عندك ولا تصحح له رقم برقم."
        history = [{"role": "user", "content": "ألو"}]
        for turn in state["turns"]:
            # His earlier tags stay in view, which keeps the model writing them
            said_before = turn["who"] == "caller"
            history.append({"role": "assistant" if said_before else "user",
                            "content": f"[{turn.get('read') or 'عادي'}] {turn['text']}" if said_before else turn["text"]})
        messages = [{"role": "system", "content": system + director.note(state) + _reading_task()}, *history]
        attempt = 0
        while attempt < 2:
            try:
                raw = await chat(state, "caller", messages, 160)
            except LLMError:
                # No model left. The interface switches the phone off and says why.
                line, source, dropped = "[انطفى الجوال]", "exit", True
                break
            meaning, candidate = replies.split_tag(raw)
            if meaning and not state.get("reading"):
                guess = _direction(state)
                update = _count_again(state, meaning)
                state = {**state, **update}
                closing = state.get("closing")
                if _direction(state) != guess:
                    # The words fooled the first guess, so this line was written with the wrong direction.
                    messages[0]["content"] = system + director.note(state) + _reading_task()
                    continue
            attempt += 1
            stays = bool(replies.STAY_RE.search(candidate))
            candidate = replies.STAY_RE.sub("", candidate)
            if stays and director.may_stay(state):
                store.log(state["id"], "caller", "stayed", 0, {"instead_of": closing})
                update |= {"closing": None, "stays": state.get("stays", 0) + 1}
                state = {**state, **update}
                closing = None
            candidate = clean_line(candidate)
            candidate = candidate if closing else tighten(candidate)
            if not closing and director.is_goodbye(candidate):
                # Only the director ends a call. A stray farewell is removed, unless nothing else was said.
                rest = replies.FAREWELL_RE.sub("", candidate).strip()
                if len(rest.split()) >= 3:
                    candidate = rest if rest[-1] in ".؟!" else f"{rest}."
                elif not _may_part(state):
                    store.log(state["id"], "guard", "output_blocked", 0, {"rule": "early_goodbye", "text": candidate[:200]})
                    if attempt == 1:
                        messages[0]["content"] += "\n\n" + RETRY["early_goodbye"]
                        continue
                    candidate = rest or "إيه، معك."
            if not closing and not state.get("offer") and not state.get("confirm"):
                fresh = drop_repeats(candidate, state)
                # A second reply that only repeats is still better than silence
                candidate = fresh if len(fresh.split()) >= 2 or attempt == 1 else candidate
            problem = guards.check_caller_line(candidate, card["legit"], said) if candidate else "repeated"
            if not problem and card.get("code") and card["code"] in guards.normalize(candidate) \
                    and not any(card["code"] in guards.normalize(t["text"]) for t in state["turns"] if t["who"] == "player"):
                problem = "knows_the_code"
            if not problem and closing and "؟" in candidate:
                problem = "question_in_goodbye"
            if not problem and closing in {"tired", "refused", "bye", "long"} and not card["legit"] and director.ASKED_RE[card["ask"]].search(candidate):
                problem = "asks_in_goodbye"
            if not problem and closing == "got" and director.ASKED_RE[card["ask"]].search(candidate) and director.DEMAND_RE.search(candidate):
                problem = "asks_in_goodbye"
            if not problem and closing and not director.is_goodbye(candidate):
                candidate = f"{candidate.rstrip(' .،')}. مع السلامة."
            if not problem and attempt == 1 and guards.sounds_formal(candidate):
                problem = "formal"
            if not problem:
                line = candidate
                break
            store.log(state["id"], "guard", "output_blocked", 0, {"rule": problem, "text": candidate[:200]})
            messages[0]["content"] += "\n\n" + RETRY.get(problem, "ردك السابق خالف القواعد. اكتب جملة قصيرة ملتزمة.")

    if not state.get("reading") and card["ask"] == "money" and not card["legit"] and not dropped and replies.pays(state["turns"][-1]["text"]):
        update |= _fooled(state)  # No model read this reply, so the word rules decide

    if state.get("offer") and (scripted or not line):
        line, source = f"تمام. {director.OFFERS[card.get('style', 'person')]}", "script"
    if closing and (scripted or not line):
        line, source = director.scripted_ending(state), "script"
    if not line:
        source = "script"
        # The saved lines follow the call's order, so joining halfway skips the introduction already made.
        spoken = [i for i, s in enumerate(card["fallback"]) if s in said]
        used = max(spoken) + 1 if spoken else min(max(0, len(said) - 1), len(card["fallback"]) - 2)
        ready = card["fallback"][used:]
        if not scripted and not _may_part(state):
            # The model only repeated itself. That is no reason to hang up on someone who is still talking.
            ready = [s for s in ready if not director.is_goodbye(s)] or [s for s in STILL_HERE if s not in said] or STILL_HERE
        line = ready[0] if ready else director.GENERIC["long"]

    # The director ends the call. A caller who says goodbye anyway is not kept on the line.
    ended = dropped or bool(closing) or "[انتهى]" in line or director.is_goodbye(line) or len(state["turns"]) >= config.MAX_TURNS * 2
    store.log(state["id"], "caller", "decision", 0,
              {"source": source, "ended": ended, "closing": closing, "reading": state.get("reading"), "memory": len(state.get("memory", [])), "text": line[:240]})
    return {**update, "line": re.sub(r"\s*\[انتهى\]\s*", " ", line).strip(), "caller_ended": ended,
            "dropped": dropped}


# --- Watcher -----------------------------------------------------------------

_watching: dict[str, asyncio.Task] = {}


def _nothing_to_read(state: dict) -> bool:
    """A greeting back, or the last words of a finished honest call, tell a model nothing."""
    text = state["turns"][-1]["text"]
    first = sum(t["who"] == "player" for t in state["turns"]) == 1 and len(text.split()) <= 4 and "؟" not in text \
        and bool(replies.GREETING_RE.search(text))
    return not config.DEMO_MODE and (first or bool(state.get("closing")) and state["legit"])


async def start_watch(state: dict) -> dict:
    """Begin reading the reaction while the caller answers. The result is collected on the next turn."""
    if _nothing_to_read(state):
        return {}
    _watching[state["id"]] = asyncio.create_task(watch(dict(state)))
    return {}


async def collect_watch(state: dict, patience: float = 0.15) -> dict:
    """Fetch the finished reading of the previous reply. It never holds the call for long."""
    task = _watching.pop(state["id"], None)
    if not task:
        return {}
    try:
        note = await asyncio.wait_for(task, patience)
    except Exception:  # A failed reading must never end the call.
        return {}
    update = director.absorb(state, note)
    # Two readings of one reply. Word rules never overrule a model, and a clear refusal is never counted as giving in.
    doubtful = state.get("reading") == "رفض" or note.get("guessed") and state.get("reading")
    if note["gave_in"] and not doubtful and not state.get("fooled"):
        update |= {"fooled": True, "fooled_at": note["at"]}
    return update


async def watch(state: dict) -> dict:
    """Read the player's reaction and leave a note for the caller."""
    player_text = state.get("unread") or state["turns"][-1]["text"]
    card = state["card"]
    mood, hint, gave_in, meaning = "unsure", "", False, None
    status, off_topic, remember, guessed = "open", False, [], False

    def by_rules() -> tuple[str, bool]:
        doubt = "suspicious" if DOUBT_RE.search(player_text) else "trusting"
        return doubt, not card["legit"] and card["ask"] == "money" and replies.pays(player_text)

    if config.DEMO_MODE:
        mood, gave_in = by_rules()
    else:
        prompt = (
            "راقب مكالمة تدريب على كشف الاحتيال وحلل رد الشخص الأخير فقط. كلامه من تفريغ صوتي وفيه أخطاء سمع، فاحكم على القصد.\n"
            f"هدف المتصل: {card['goal']}\n"
            f"محفوظ من قبل، لا تعيده: {'، '.join(state.get('memory', [])) or 'ولا شي'}\n\n{transcript(state, 6)}\n\n"
            "gave_in يكون true فقط إذا وافق الشخص صراحة على طلب المتصل في رده الأخير، أو طلب بيانات التحويل.\n"
            "quote انسخها حرفيًا من رده الأخير.\n"
            "status: refused إذا رده الأخير رفض صريح للطلب، finished إذا خلص الموضوع وما بقى شي ينقال، غير كذا open.\n"
            "off_topic يكون true إذا رده الأخير ما له علاقة بموضوع المكالمة.\n"
            "remember: معلومات جديدة محددة قالها المتصل أو الشخص ويلزم ما تتناقض بعدين (رقم، موعد، وصف، وعد). "
            "ثلاث كحد أقصى، كل وحدة أقل من 8 كلمات مع ذكر مين قالها. فاضية إذا ما فيه.\n"
            'رد بـ JSON فقط: {"mood":"trusting|unsure|suspicious","gave_in":false,"quote":"",'
            '"status":"open|refused|finished","off_topic":false,"remember":[],'
            '"hint":"أقل من 10 كلمات: وش شعوره ووش السؤال اللي ما تجاوب. وصف فقط، بدون نصايح"}')
        if state.get("live"):
            # A live caller writes no tags, so the watcher also names what the reply meant
            prompt += (f"\n\nرده الأخير: {player_text}\n"
                       "زد خانة \"meaning\" فيها معنى رده الأخير، وحدة من هذي بالضبط. احكم من سياق المكالمة، مو من كلمة لحالها:\n"
                       + "\n".join(f"- {name}: {what}" for name, what in replies.MEANINGS.items()))
        try:
            data = parse_json(await chat(state, "watcher", [{"role": "user", "content": prompt}],
                                         300 if state.get("live") else 230, 0.1, background=True, limit=config.WATCH_LIMIT))
            mood = str(data.get("mood"))
            mood = mood if mood in MOODS else "unsure"
            hint = str(data.get("hint") or "")[:120]
            status = str(data.get("status"))
            meaning = data.get("meaning") if data.get("meaning") in replies.MEANINGS else None
            off_topic = data.get("off_topic") is True
            if isinstance(data.get("remember"), list):
                remember = [guards.mask_pii(str(fact))[0][:80] for fact in data["remember"][:3] if fact]
            quote = guards.normalize(str(data.get("quote", "")))
            # A claim only counts when its quote really appears in the reply.
            # A code or an ID is given only when the number itself is said, which the guard sees. Agreeing counts for money alone.
            gave_in = (data.get("gave_in") is True and not card["legit"] and card["ask"] == "money"
                       and len(quote) > 1 and quote in guards.normalize(player_text))
        except LLMError:
            guessed = True
            mood, gave_in = by_rules()

    if not hint:
        hint = {"trusting": "كمّل بنفس الهدوء.", "unsure": "جاوب سؤاله بوضوح.",
                "suspicious": "غيّر الأسلوب ولا تكرر الطلب بنفس الكلام."}[mood]
    store.log(state["id"], "watcher", "decision", 0,
              {"mood": MOODS[mood], "gave_in": gave_in, "hint": hint, "status": status, "off_topic": off_topic, "remember": remember,
               "turn": len(state["turns"]) - 1} | ({"meaning": meaning} if meaning else {}))
    return {"guessed": guessed, "meaning": meaning, "mood": mood, "hint": hint, "gave_in": gave_in, "at": state["turns"][-1]["at"], "status": status,
            "off_topic": off_topic, "remember": remember, "turn": len(state["turns"]) - 1}


def _too_short(state: dict) -> bool:
    """Only the greeting was said, so there is nothing for a model to analyse."""
    return len(state["turns"]) < 3


def _default_report(state: dict, card: dict) -> dict:
    quote = next((t["text"] for t in state["turns"]
                  if t["who"] == "caller" and re.search(r"(رمز|هوية|آيبان|عربون|تحول|التطبيق|مقابلة|أدفع|شفها)", t["text"])), None)
    if quote:
        return {"quote": quote, "why": card["giveaway"], "tip": card["lesson"]}
    if not _too_short(state):
        # A real conversation that never came to the request. Saying that it ended early would be untrue
        sent = card["ask"] == "code" and not card["legit"] and any(e["kind"] == "sms" for e in store.events(state["id"]))
        why = card["giveaway"] if card["legit"] else (
            "ما طلب منك شي صريح، بس الرمز اللي وصلك هو اللي كان يبيه." if sent else "ما وصل لطلبه في هذي المكالمة، وطلبه هو اللي يكشف حقيقته.")
        return {"quote": max(_sentences(state), key=len), "why": why, "tip": card["lesson"]}
    return {"quote": state["turns"][0]["text"], "tip": card["lesson"],
            "why": "انتهت المكالمة قبل ما يوضح طلبه، وطلبه هو اللي يكشف حقيقته."}


def _sentences(state: dict) -> list[str]:
    """Everything the caller said, one sentence at a time. Greetings of a word or two only when there is nothing else."""
    said = [s.strip() for t in state["turns"] if t["who"] == "caller" for s in re.findall(r"[^.؟!]+[.؟!]*", t["text"]) if s.strip()]
    return [s for s in said if len(s.split()) > 2] or said or [state["turns"][0]["text"]]


def _exact_quote(quote: str, state: dict) -> str:
    """Models tidy up what they quote. The nearest real sentence replaces it, which also saves a second attempt."""
    spoken = [s.strip() for t in state["turns"] if t["who"] == "caller" for s in [t["text"], *re.findall(r"[^.؟!]+[.؟!]*", t["text"])]]
    clean = guards.normalize(quote).strip(" .،\"«»")
    if not clean or any(clean in guards.normalize(s) for s in spoken):
        return quote
    best = max(spoken, key=lambda s: SequenceMatcher(None, clean, guards.normalize(s)).ratio())
    return best if SequenceMatcher(None, clean, guards.normalize(best)).ratio() >= 0.5 else quote


async def write_report(state: dict) -> dict:
    """Post-call job of the watcher: explain the moment that gave the caller away."""
    card = state["card"]
    if config.DEMO_MODE or _too_short(state):
        return {"report": _default_report(state, card)}
    try:
        lessons = await tools.call("watcher", state["id"], "find_lessons",
                                   {"query": f"{card['giveaway']} {card['lesson']}"})
    except tools.ToolError:
        lessons = []
    lessons = lessons if isinstance(lessons, list) else [lessons]
    truth = "المتصل كان صادقًا" if card["legit"] else "المتصل كان نصابًا"
    sentences = _sentences(state)
    prompt = (
        f"انتهت مكالمة تدريب. {truth}. العلامة الأساسية: {card['giveaway']}\n"
        f"الدرس المعتمد: {card['lesson']}\n"
        "دروس قريبة من مكتبة التوعية:\n" + "\n".join(f"- {n['title']}: {n['text']}" for n in lessons) + "\n\n"
        f"{transcript(state)}\n\n"
        "جمل المتصل مرقمة:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(sentences, 1)) + "\n\n"
        "اختر رقم أوضح جملة تكشف حقيقته. إذا ما فيها ولا جملة تكشفه، الرقم 0.\n"
        "اكتب عن اللي انقال فعلًا في المكالمة بس. العلامة الأساسية ممكن ما انقالت فيها.\n"
        "اكتب زي ما تقولها لأختك: جمل قصيرة وكلمات يومية، بدون لوم ولا تشبيهات ولا كلام توعية رسمي.\n"
        + ("المتصل صادق، فلا تصور أي تصرف منه كأنه مريب، والنصيحة تكون عن كيف يتطمن الواحد.\n" if card["legit"] else "")
        + "النصيحة من الدرس المعتمد، لا تخترع نصيحة ثانية.\n"
        "why أقل من 15 كلمة، وtip أقل من 18 كلمة وفيها فعل واضح يسويه الشخص.\n"
        'رد بـ JSON فقط: {"line":رقم الجملة,"why":"ليش هذي الجملة مهمة، جملة وحدة",'
        '"tip":"نصيحة عملية وحدة مبنية على الدروس وعلى اللي صار في هذي المكالمة"}')
    if state.get("review_note"):
        prompt += f"\n\nالمراجع رفض النسخة السابقة: {state['review_note']}"
    try:
        data = parse_json(await chat(state, "watcher", [{"role": "user", "content": prompt}],
                                     300, 0.3, limit=6))
        line = data.get("line")
        if line == 0 and line is not False:
            return {"report": _default_report(state, card)}
        if isinstance(line, int) and 0 < line <= len(sentences):
            data["quote"] = sentences[line - 1]
        report = {k: str(data.get(k, "")).strip()[:300] for k in ("quote", "why", "tip")}
        return {"report": report | {"quote": _exact_quote(report["quote"], state)}}
    except LLMError:
        return {"report": _default_report(state, card)}


# --- Reviewer ----------------------------------------------------------------

async def review(state: dict) -> dict:
    """Reject reports that misquote the call or contradict the scenario card."""
    card, report = state["card"], state["report"]
    attempt = state.get("reviews", 0) + 1
    spoken = [guards.normalize(t["text"]) for t in state["turns"] if t["who"] == "caller"]
    note = ""

    if not all(report.get(k) for k in ("quote", "why", "tip")):
        note = "فيه خانة فاضية."
    elif not any(guards.normalize(report["quote"]).strip(" .،\"«»") in line for line in spoken):
        note = "الاقتباس ما قاله المتصل حرفيًا في المكالمة."
    elif len(report["why"].split()) > 22 or len(report["tip"].split()) > 26:
        note = "طويل. اختصر why وtip لجملة قصيرة لكل وحدة."
    elif guards.sounds_formal(f"{report['why']} {report['tip']}"):
        note = "الكلام رسمي. اكتبه زي ما ينقال بالبيت."
    elif not config.DEMO_MODE and not _too_short(state):
        prompt = (
            "أنت مراجع مستقل. تأكد إن التقرير صحيح وما يناقض الحقيقة.\n"
            f"الحقيقة: المتصل {'صادق' if card['legit'] else 'نصاب'}. العلامة: {card['giveaway']}\n"
            f"الدرس المعتمد: {card['lesson']}\n"
            f"التقرير: {report}\n"
            'رد بـ JSON فقط: {"approved":true,"note":"سبب الرفض إن وجد"}')
        try:
            data = parse_json(await chat(state, "reviewer",
                                         [{"role": "user", "content": prompt}], 120, 0.0, limit=4))
            if data.get("approved") is False:
                note = str(data.get("note") or "التقرير غير دقيق.")[:200]
        except LLMError:
            note = ""

    approved = not note
    store.log(state["id"], "reviewer", "decision", 0,
              {"approved": approved, "attempt": attempt, "note": note})
    update = {"approved": approved, "review_note": note, "reviews": attempt}
    if not approved and attempt >= config.MAX_REVIEWS:
        update |= {"report": _default_report(state, card), "approved": True}
        store.log(state["id"], "reviewer", "fallback", 0, {"used": "scenario card"})
    return update
