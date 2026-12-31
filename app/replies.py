"""What the player meant: agreeing, refusing, paying or leaving.

The caller's model decides, because people say these things in endless ways. It names the meaning in a short tag
before its own line, so understanding costs no extra request. The word rules below are only a first guess, and the
fallback when a model gives no tag. They know common phrases and miss most others, so they are not tuned further.

A word alone proves little in Arabic: "بحول لك" gives in, while "ما بحول لك" refuses. Every match is therefore
checked against the words just before it.
"""

import re

MEANINGS = {
    "عادي": "سولف، رد السلام، أو قال معلومة",
    "يسأل": "يستفسر، يشك، أو ما فهم",
    "وافق": "قبل كلامك أو اقتراحك",
    "رفض": "ما يبي أو ما بيعطيك، حتى لو بلطف أو بدون كلمة لا. لو يبي وقت ثاني أو بديل، هذا مو رفض",
    "بيقفل": "يودعك، يشكرك وخلص، أو سألته يبي شي ثاني وقال لا",
    "بيدفع": "بيحول لك الحين، أو حول، أو طلب حسابك عشان يحول. لو قال كاش أو بعد ما أشوف، هذا مو بيدفع",
    "غلطان": "يقول إن الرقم غلط ومو هو الشخص",
}
TAG_RE = re.compile(r"[\[(]\s*(" + "|".join(MEANINGS) + r")\s*[\])]\s*:?\s*")

_BEFORE = {"ما", "لا", "ولا", "مو", "مب", "ماني", "مانيب", "مانب", "بدون", "ليش", "ليه", "لو", "إذا", "اذا", "قبل", "كيف", "مستحيل"}


def _word(*options: str) -> re.Pattern:
    return re.compile(r"(?<!\w)(?:" + "|".join(options) + r")(?!\w)")


def affirmed(pattern: re.Pattern, text: str) -> bool:
    """True when the pattern appears and none of the two words before it, in the same clause, cancels it."""
    for match in pattern.finditer(text):
        clause = re.split(r"[،.؟!]", text[:match.start()])[-1].split()
        near = set(clause[-2:]) - ({"لا"} if clause[-1:] != ["لا"] else set())  # "لا عادي تمام" still agrees
        if not near & _BEFORE:
            return True
    return False


GOODBYE_RE = re.compile(
    r"(?<!\w)(مع السلام[ةه]|في [أا]مان الله|فمان الله|باي|يلا سلام|سلام$|(بقفل|لازم [أا]قفل|خلني [أا]قفل)"
    r"(?!\s+(ال)?(بطاق|حساب|طلب|باب|[إا]علان|موضوع|ملف)))(?!\w)")
BLESSING_RE = _word("الله يحفظك", "الله يسلمك", "الله يعافيك")
FAREWELL_RE = re.compile(r"[،.]?\s*(?<!\w)(مع السلام[ةه]|في [أا]مان الله|فمان الله|باي)(?!\w)[.،!]*")
THANKED_RE = re.compile(r"(شكرا|شكرًا|مشكور|يعطيك العافية|تسلم|ما قصرت)")
THANKS_RE = re.compile(r"^(طيب |تمام |لا |خلاص |أوكي |اوكي )?(شكرا|شكرًا|مشكور|مشكورة|يعطيك العافية|تسلم)( لك| جزيلا)?$")
NOTHING_RE = re.compile(r"^(لا|لأ|لالا|ولا شي|أبد|ابد|سلامتك|ما عندي|كذا تمام|بس كذا)(\s|$|،)")
WRONG_RE = re.compile(r"(غلطان|غلطانة|الرقم غلط|رقم غلط)")
QUESTION_RE = re.compile(r"(؟|(?<!\w)(ليش|ليه|كيف|وش|ايش|أيش|مين|متى|وين|مو قلت)(?!\w))")

_GIVE = r"([أا]عطي\w*|[أا]رسل\w*|[أا]حول\w*|[أا]دفع\w*|[أا]سوي\w*|[أا]كمل\w*|[أا]قول\w*)"
REFUSAL_RE = re.compile(
    r"(?<!\w)(ما (أبي|ابي|أبغى|ابغى|ابغا|أبغا|أبغي)|مابي|مابغ\w*|ما بي|لا شكر[اً]*ا?|مو مهتم\w*|مو موافق\w*|مستحيل|فكني|فكيني|انس الموضوع|ببلغ|"
    r"(ما|مارح|مارا?ح|ما را?ح|لن) ?" + _GIVE + r"|ما ب?(عطي|حول|رسل|دفع)\w*|ما [أا]قدر " + _GIVE + r"|لا ت(عطين|حاول)\w*)(?!\w)")
ACCUSING_RE = re.compile(r"(مالك دخل|وش دخلك|ما يخصك|احتيال|نصاب|حرامي)")
ALTERNATIVE_RE = re.compile(r"(?<!\w)(أبي|ابي|أبغى|ابغى|ابغا|خله|خلها|خليها|يناسبني|أفضل|الأحسن)(?!\w)")
AGREE_RE = _word("طيب", "تمام", "أوكي", "اوكي", "خلاص", "زين", "ماشي", "تم", "حلو", "جميل", "ممتاز", "كويس", "موافق", "موافقة",
                 "يصير خير", "أبشر", "ابشر", "إن شاء الله", "ان شاء الله", "مناسب", "يناسبني", "يناسب", "أكيد", "اكيد")

PROMISE_TO_PAY_RE = _word(r"بحول\w*", r"بدفع\w*", "[أا]حول لك", "[أا]حولها لك", "حولت لك", "حولتها", "حولته", "تم التحويل",
                          "موافق [أا]دفع", "موافقة [أا]دفع")
ASKS_ACCOUNT_RE = re.compile(
    r"(?<!\w)([أا]رسلي?|عطني|عطيني|وش|كم)\s+(لي\s+)?(رقم\s+(ال)?(حساب|[آا]يبان)|(رقم\s+)?(حسابك|[آا]يبانك))(?!\w)|(?<!\w)(كيف|وين|كم) [أا]حول(?!\w)")
# Paying in person, or only after seeing the goods, is the safe answer.
SAFE_PAYMENT_RE = re.compile(r"(عند الباب|كاش|نقد|الاستلام|[أا]ستلم|[أا]شوف|شفت|قدامك|من التطبيق|في الفرع|لما ت|بعد ما)")


GREETING_RE = _word("نعم", "[إا]يه?", "معك", "معاك", "هلا", "[أا]هلا", "[أا]هلين", "وعليكم", "السلام", "[أا]لو", "[أا]نا", "[أا]يوه?", "مرحبا", "حياك")


def pays(text: str) -> bool:
    if SAFE_PAYMENT_RE.search(text) or REFUSAL_RE.search(text):
        return False
    if ASKS_ACCOUNT_RE.search(text):
        return True
    return "؟" not in text and affirmed(PROMISE_TO_PAY_RE, text)


def refuses(text: str) -> bool:
    """A no to the request. "Not tomorrow, Thursday" is a counter-offer, and "is this a scam?" is a question."""
    if REFUSAL_RE.search(text):
        rest = REFUSAL_RE.sub(" ", text)
        return not (ALTERNATIVE_RE.search(rest) or "؟" in text and re.search(r"(?<!\w)لو(?!\w)", text))
    return bool(ACCUSING_RE.search(text)) and not QUESTION_RE.search(text.replace("وش دخلك", ""))


def agrees(text: str) -> bool:
    return "؟" not in text and not refuses(text) and affirmed(AGREE_RE, text)


def leaves(text: str) -> bool:
    short = len(text.split()) <= 4
    return affirmed(GOODBYE_RE, text) or short and bool(BLESSING_RE.search(text))

# The caller sees the whole call, so he may overrule a decision to end it
STAY_RE = re.compile(r"[\[(]\s*كمّ?ل\s*[\])]\s*:?\s*")


def split_tag(raw: str) -> tuple[str | None, str]:
    """The model's reading of the last reply, and the words it wants to say."""
    match = TAG_RE.match(raw.lstrip())
    return (match[1] if match else None), TAG_RE.sub("", raw).strip()


def by_rules(text: str) -> str:
    """A first guess without a model."""
    if WRONG_RE.search(text):
        return "غلطان"
    for meaning, reader in (("رفض", refuses), ("بيدفع", pays), ("بيقفل", leaves)):
        if reader(text):
            return meaning
    if THANKS_RE.match(text.strip(" .،!؟")):
        return "بيقفل"
    return "يسأل" if QUESTION_RE.search(text) else "وافق" if agrees(text) else "عادي"
