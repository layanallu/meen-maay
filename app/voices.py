"""Voices made from a description, for callers that no built-in voice fits. OpenAI makes each one once, for free.

The built-in Indian voices are both women's, so the courier needs his own. Until a voice is made, or when it can not be,
the caller uses a built-in one.
"""

import asyncio
import hashlib
import logging

import httpx

from . import config, store

log = logging.getLogger("uvicorn.error")

COURIER = (
    "An original adult South Indian man, a native Malayalam speaker from Kerala who has delivered parcels in Riyadh for years. {who} "
    "He speaks the broken, simple Gulf Arabic of Indian workers mixed with basic English, and his strong Malayali accent is clear in both "
    "languages from the first word: retroflex t and d, v in place of w, tapped r, quick even syllables, and the lilting rise and fall of "
    "Malayalam. Arabic sounds he does not have are flattened: ain becomes a plain vowel, heavy h becomes a light h, kh becomes k. "
    "Everyday phone voice, natural and sincere. Never a caricature, never a native Arab accent, never an American or British one."
)
COURIER_LINES = (
    "هالو، السلام عليكم مدام. أنا رفيق، ديليفري طرد إكسبرس. أنا الهين عند مسجد، بيت وين؟ رايت ولا لفت؟ "
    "Okay madam, no problem. أنا يجي فايف مينت، كمسة دقيقة بس. كود مو الهين مدام، كود إند الباب. "
    "لوكيشن هزا زين، بس أنا ما يعرف باب كم. أوكي أوكي، أنا فيه برا. Thank you madam، مع السلامة."
)
SAUDI = (
    "An original Saudi {who} from Riyadh. Contemporary urban Najdi Arabic: the letter qaf is often a hard g, jeem is a soft Saudi j, never "
    "the Egyptian g, and there is no Egyptian, Levantine or formal newsreader sound at all. {how} A real person on a phone call, "
    "not an announcer or a service line."
)
# name: (description, lines that guide it)
DESIGNS = {
    "rafiq-2": (COURIER.format(who="In his forties, with a warm, medium-low, slightly rough voice, patient and friendly."), COURIER_LINES),
    "rafiq-4": (COURIER.format(who="In his fifties, with a deep, warm, slightly rough voice, unhurried and kind. His accent is very strong, "
                                   "stronger than his years in Riyadh would suggest."), COURIER_LINES),
    "saudi-1": (SAUDI.format(who="man in his mid twenties", how="Bright, fast and playful, with a smile in the voice and quick changes of pitch."),
                "هلا والله! شف، أنا توني طالع من الدوام والدنيا زحمة، بس قلت أكلمك قبل لا يروح علي. لا والله؟ هههه، عليك نور. طيب وش رايك، نخلصها الحين؟"),
    "saudi-2": (SAUDI.format(who="man in his late fifties", how="Deep, slow and weathered, with long vowels, calm pauses and quiet authority."),
                "يا هلا، حياك الله. على مهلك، ما احنا مستعجلين. أنا رجال كبير وأحب الأمور تمشي بهدوء. إيه، زين. أجل خلنا نتفاهم على الشي هذا."),
    "saudi-3": (SAUDI.format(who="woman in her thirties", how="Warm, expressive and a little amused, with lively intonation and clear emphasis."),
                "هلا هلا، كيف الحال؟ لا لحظة، خلني أشوف. إيه لقيتها. والله معليش على الإزعاج، بس الموضوع ما ياخذ دقيقة. أما عاد! طيب، وش تبيني أسوي؟"),
    "saudi-4": (SAUDI.format(who="man in his thirties", how="Confident, warm and medium-low, relaxed rhythm, sounds like a friendly man you already know."),
                "هلا والله، كيف الحال؟ عساك طيب. شف، أنا داق عليك بخصوص الموضوع اللي تكلمنا فيه قبل يومين، وقلت أخلصه معك الحين بدل ما نأجله. لا لا، ما عليك، السالفة بسيطة وما تاخذ دقيقتين. إيه بالضبط، كذا عليك نور. طيب، خلني أقرأ لك اللي عندي، وإذا فيه شي مو واضح وقفني وقل لي. الجو اليوم حار والدائري زحمة، فقلت أجلس في السيارة وأكلمك براحتي. وش رايك، يناسبك العصر ولا المغرب أحسن لك؟"),
    "saudi-5": (SAUDI.format(who="man in his forties", how="Dry, slightly hoarse and matter of fact, short falling sentences, a busy man who has things to do."),
                "هلا والله، كيف الحال؟ عساك طيب. شف، أنا داق عليك بخصوص الموضوع اللي تكلمنا فيه قبل يومين، وقلت أخلصه معك الحين بدل ما نأجله. لا لا، ما عليك، السالفة بسيطة وما تاخذ دقيقتين. إيه بالضبط، كذا عليك نور. طيب، خلني أقرأ لك اللي عندي، وإذا فيه شي مو واضح وقفني وقل لي. الجو اليوم حار والدائري زحمة، فقلت أجلس في السيارة وأكلمك براحتي. وش رايك، يناسبك العصر ولا المغرب أحسن لك؟"),
    "saudi-6": (SAUDI.format(who="woman in her twenties", how="Clear, light and quick, friendly and confident, with natural laughter close to the surface."),
                "هلا هلا، كيفك؟ عساك بخير. والله كنت بدق عليك الصبح بس انشغلت، وقلت ما يصير أنسى. شوف، الموضوع بسيط مرة، بس أبغاك تركز معي دقيقة وحدة. لا والله؟ أما عاد! طيب الحمدلله إنها جت على كذا. إيه، هذا اللي أقصده بالضبط. خلني أشيك لك الحين، ثانية بس. لقيتها، كل شي تمام. وإذا ما يناسبك اليوم، عادي نخليها بكرة العصر، أنا موجودة لين الساعة خمس. وش قلت؟"),
    "saudi-7": (SAUDI.format(who="woman in her forties", how="Lower, calm and capable, polite but firm, measured pace."),
                "هلا هلا، كيفك؟ عساك بخير. والله كنت بدق عليك الصبح بس انشغلت، وقلت ما يصير أنسى. شوف، الموضوع بسيط مرة، بس أبغاك تركز معي دقيقة وحدة. لا والله؟ أما عاد! طيب الحمدلله إنها جت على كذا. إيه، هذا اللي أقصده بالضبط. خلني أشيك لك الحين، ثانية بس. لقيتها، كل شي تمام. وإذا ما يناسبك اليوم، عادي نخليها بكرة العصر، أنا موجودة لين الساعة خمس. وش قلت؟"),
}
# Everything that can be listened to, with where its sound comes from: name, a woman's voice, words for the page.
# OpenAI has no built-in Saudi voice. Its two Arabic ones, nader and yomna, are Egyptian, so they are left out.
MADE = [("saudi-1", False, "سعودي شاب مرح"), ("saudi-4", False, "سعودي ثلاثيني واثق"), ("saudi-5", False, "سعودي أربعيني جاف"),
        ("saudi-2", False, "سعودي كبير رزين"), ("saudi-6", True, "سعودية شابة سريعة"), ("saudi-3", True, "سعودية ثلاثينية معبّرة"),
        ("saudi-7", True, "سعودية أربعينية هادية"), ("rafiq-2", False, "رفيق الشايب"), ("rafiq-4", False, "رفيق الشايب، لكنته أقوى")]
BUILT_IN = [(name, sex == "f", origin) for origin, group in {
    "عام": "cedar:m marin:f", "تركي": "orkun:m yaz:f", "أمريكي": "meridian:m gleam:f cinder:m delta:f", "بريطاني": "vesper:m halo:f",
    "إيرلندي": "stone:m willow:f", "أسترالي": "ripple:m pearl:f quartz:f", "فلبيني": "beacon:m", "هندي": "aabha:f nira:f",
    "إسباني": "lino:m senda:f", "مكسيكي": "destello:m luciernaga:f", "أرجنتيني": "compas:m hornero:m calandria:f",
    "برازيلي": "tempo:m bossa:f", "فرنسي": "sillage:m brise:f", "ألماني": "flitz:m nuri:f juni:f", "صيني": "tanyang:m bailin:f",
    "ياباني": "shida:m harema:f", "كوري": "sandeul:m noeul:f"}.items() for name, sex in (item.split(":") for item in group.split())]
CATALOG = {name: {"name": name, "female": female, "label": label, "made": name in DESIGNS} for name, female, label in [*MADE, *BUILT_IN]}
_made: dict[str, str] = {}
_why: dict[str, str] = {}  # Why a voice is still missing, for the trial page
_making = asyncio.Lock()


def _key(name: str) -> str:
    """A changed description or another OpenAI account needs a new voice."""
    return f"voice:{name}:" + hashlib.sha256("|".join([*DESIGNS[name], config.OPENAI_API_KEY]).encode()).hexdigest()[:16]


async def make() -> None:
    """Make the voices that are still missing. Runs beside the server, which does not wait for it."""
    if _making.locked():
        return
    async with _making:
        saved = store.settings()
        _made.update({name: saved[_key(name)] for name in DESIGNS if _key(name) in saved})
        async with httpx.AsyncClient(timeout=150, headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"}) as client:
            for name in DESIGNS:
                if name not in _made and not await _ask(client, name):
                    return  # Every other one would be refused too


async def _ask(client: httpx.AsyncClient, name: str) -> bool:
    """Two tries, the second without the lines, in case those were the problem. False when asking for more is useless."""
    description, lines = DESIGNS[name]
    body = {"type": "prompt", "model": "auto", "name": f"meen-maay {name}", "prompt": description}
    for extra in ({"script_hint": lines}, {}):
        try:
            answer = await client.post(config.VOICES_URL, json=body | extra)
            answer.raise_for_status()
            _made[name] = str(answer.json()["id"])
        except httpx.HTTPStatusError as exc:
            _why[name] = f"{exc.response.status_code} {exc.response.text[:300]}"
            if exc.response.status_code in {401, 403, 404, 429}:
                log.warning("voices: %s was not made, %s", name, _why[name])
                return False
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            _why[name] = type(exc).__name__
        else:
            store.save_settings({_key(name): _made[name]})
            _why.pop(name, None)
            return True
    log.warning("voices: %s was not made, %s", name, _why[name])
    return True


def why_missing(name: str) -> str:
    return _why.get(name, "")


def made(name: str) -> bool:
    return name in _made


def sent(name: str) -> str | dict:
    """How a session asks for a voice."""
    return {"id": _made[name]} if name in _made else name
