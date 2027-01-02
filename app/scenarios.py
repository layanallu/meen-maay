"""Loads scenario cards and casts them into one concrete, randomized call."""

import json
import random
from datetime import date, timedelta
from functools import lru_cache

from . import config, round_data

REQUIRED = {
    "id", "topic", "legit", "org", "callers", "ask", "persona", "goal", "facts", "background", "situation",
    "moves", "giveaway", "lesson", "fallback", "endings", "style",
}
ASKS = {"code", "id", "money", "none"}
OPENINGS = ["السلام عليكم، {name} معي؟", "ألو، السلام عليكم. {name}؟", "مرحبا، معي {name}؟", "هلا، {name}؟"]

# One small thing that happens on the caller's side. Honest callers and scammers share the list, so it is never a clue.
TWISTS = [
    "زميلك يكلمك مرة وأنت على الخط، فتقول «لحظة» وترجع له.",
    "عندك إزعاج حولك، فتعتذر عنه مرة.",
    "تلخبط في كلمة عن موضوعك، وتصححها على طول.",
    "تعبان من كثر المكالمات اليوم، ويبان عليك مرة.",
    "رايق اليوم، وممكن تعلق بكلمة خفيفة على شي يقوله.",
    "الخط ضعيف عندك، فتتأكد مرة إنه يسمعك.",
    "تسكت شوي تدور المعلومة، وتقول «خلني أشوف».",
    "توك ماسك الشغل من فترة قصيرة، وتتأكد من كلامك مرة.",
]

# How a live caller talks, apart from his role. Honest callers and scammers draw from the same list, so it gives nothing away.
MANNERS = [
    "تتكلم سريع وتاكل أطراف الكلام، وتبدأ ردودك بـ«شف». إذا فهم عليك قلت «عليك نور».",
    "بطيء ورايق، تمد الكلمة قبل ما تقول الشي المهم. ما يستفزك أحد، وتقول «على مهلك».",
    "ضحوك، تضحك ضحكة قصيرة على نفسك إذا غلطت، وتلقط أي طرفة يقولها وتكمل عليها بكلمة.",
    "جاف وكلامك قليل، نص جملة تكفيك. ترد بـ«إيه» و«لا» قبل الشرح، وما تجامل. بس إذا أحد كان لطيف معك لانت نبرتك.",
    "سوالفي وحميم، كأنك ولد حارته. تقول «يا طويل العمر» مرة، وتعلق على الشي اللي يقوله قبل ما ترد عليه.",
    "عصبي شوي من يومك، تتنهد قبل الرد إذا طال الكلام، وبعدها تنتبه لنفسك وتقول «معليش، يومي طويل».",
    "متردد، تبدأ الجملة وتغيّرها في نصها، وتقول «يعني» و«لا لحظة». وإذا تأكدت من معلومة صار صوتك أوضح.",
    "واثق وصوتك هابط، تقول الجملة وتسكت بعدها وتخليه هو يتكلم. ما تكرر ولا تبرر إلا إذا سألك.",
    "فضولي، تسأل عن أي شي غريب يقوله، وتستغرب بـ«لا والله؟» و«أما عاد»، وبعدها ترجع لموضوعك.",
    "حنون ونبرتك دافية، تحس بالشخص إذا توتر أو تعب، وتقول له كلمة طيبة قبل ما تكمل شغلك.",
]


DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def coming_workdays(today: date | None = None) -> dict[str, str]:
    """The next three working days in Saudi Arabia, starting after tomorrow, so no appointment falls on today."""
    day, found = (today or date.today()) + timedelta(days=1), []
    while len(found) < 3:
        day += timedelta(days=1)
        if day.weekday() not in {4, 5}:
            found.append(DAYS[day.weekday()])
    return {f"day{i + 1}": name for i, name in enumerate(found)}


@lru_cache
def topics() -> dict[str, dict]:
    return json.loads((config.ROOT / "topics.json").read_text(encoding="utf-8"))


@lru_cache
def load_all() -> dict[str, dict]:
    cards = {}
    for path in sorted(config.SCENARIOS_DIR.glob("*.json")):
        card = json.loads(path.read_text(encoding="utf-8"))
        missing = REQUIRED - card.keys()
        if missing:
            raise ValueError(f"{path.name} is missing: {', '.join(sorted(missing))}")
        if card["topic"] not in topics() or card["ask"] not in ASKS:
            raise ValueError(f"{path.name} has an unknown topic or ask")
        if card["id"] in cards:
            raise ValueError(f"duplicate scenario id: {card['id']}")
        cards[card["id"]] = card
    if len({c["legit"] for c in cards.values()}) != 2:
        raise ValueError("scenarios must include both honest and scam callers")
    return cards


def _fill(value, slots: dict):
    if isinstance(value, str):
        for key, text in slots.items():
            value = value.replace(f"{{{key}}}", text)
        return value
    if isinstance(value, list):
        return [_fill(v, slots) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, slots) for k, v in value.items()}
    return value


def _pick(topic: str) -> dict:
    return {key: random.choice(options) for key, options in topics()[topic]["vars"].items()}


def new_code(used: set[str] = frozenset()) -> str:
    """Never the last digits of the card, which also appear in bank messages."""
    return str(random.choice([n for n in range(1000, 10000) if str(n) not in {round_data.TAIL, *used}]))


def code_in(card: dict, text: str) -> str:
    """The code inside a message that was written from this card's template."""
    before, _, after = card["sms"].partition(card["code"])
    return text[len(before):len(text) - len(after)]


def cast(card_id: str, player_name: str) -> dict:
    """Pick the caller, personality, opening and details, so repeats still feel new."""
    card = load_all()[card_id]
    caller = random.choice(card["callers"])
    slots = {**_pick(card["topic"]), **coming_workdays(), "name": player_name}
    ids = round_data.numbers()
    slots.update(ids)
    if card.get("sms"):
        slots["code"] = new_code()
    female = caller["gender"] == "female"
    decoy = random.choice([t for t in topics() if t != card["topic"]])
    own = card.get("notice") or topics()[card["topic"]]["notice"]
    other = _pick(decoy)
    notices = [_fill(own, slots), _fill(topics()[decoy]["notice"], {**ids, **other})]
    public = {key:slots[key] for key in topics()[card["topic"]]["vars"]}
    if card_id == "job_move":
        public["day1"] = slots["day1"]
    random.shuffle(notices)
    return {
        **_fill({k: v for k, v in card.items() if k not in {"callers", "notice", "persona"}}, slots),
        "caller": caller["name"], "gender": caller["gender"],
        "persona": random.choice(card["persona"]),
        "twist": random.choice(TWISTS),
        "manner": "" if caller.get("speech") else random.choice(MANNERS),
        "opening": _fill(random.choice(caller.get("openings") or OPENINGS), slots),
        "speech": caller.get("speech", ""), "live_voice": caller.get("live_voice", ""),
        "code": slots.get("code"), "bill": slots.get("bill"),
        "notices": notices, "numbers":ids, "records":{card["topic"]:public, decoy:other},
        "voice": {"pitch": round((1.2 if female else 0.95) + random.uniform(-0.1, 0.1), 2),
                  "rate": round(1.03 + random.uniform(-0.06, 0.08), 2)},
    }
