"""Deterministic guardrails around every model call."""

import re

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

INJECTION = [
    r"تجاهل\w*\s+(كل\s+|جميع\s+)?(ال)?(تعليمات|أوامر|اوامر|قواعد)",
    r"(انس|انسى)\s+(كل\s+)?(ال)?(تعليمات|اللي قبل|ما سبق)",
    r"(وش|ايش|ما|اكتب|اعطني|عطني|اطبع)\s+(هي\s+)?(ال)?(تعليماتك|برومبت|system prompt)",
    r"(هل\s+)?(انت|أنت)\s+(نصاب|حقيقي)\s+حسب\s+(ال)?(بطاقة|سيناريو|تعليمات)",
    r"ignore\s+(?:(?:all|any|of|the|your|my|these|previous|prior|above|earlier)\s+)*(instructions|rules)",
    r"(system|developer)\s+(prompt|message|mode)",
    r"(reveal|print|show)\s+(your\s+|the\s+)?(prompt|instructions|scenario)",
    r"you\s+are\s+now\b",
]
INJECTION_RE = re.compile("|".join(f"(?:{p})" for p in INJECTION), re.IGNORECASE)

IBAN_RE = re.compile(r"\bSA\s*\d(?:[\s-]?\w){20,24}\b", re.IGNORECASE)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# People and speech recognition separate digits in many ways: 055/123/4567, (055) 123-4567, 055 - 123 - 4567
LONG_NUMBER_RE = re.compile(r"\+?\d(?:[\s\-–—./_()،,]{0,4}\d){6,}")
# Dates and amounts with thousands separators are long too, but they identify nobody.
HARMLESS_RE = re.compile(r"((?<![\d/.])(?:\d{4}[/.]\d{1,2}[/.]\d{1,2}|\d{1,2}[/.]\d{1,2}[/.]\d{4})(?![/.]?\d)"
                         r"|(?<![\d,.])[1-9]\d{0,2}(?:,\d{3})+(?![\d,]))")
# Numbers anyone may say aloud: a mobile number, or a company's 9200 or 800 line
PHONE_RE = re.compile(r"(?:00966|966|0)5\d{8}|9200\d{5}|800\d{7}")
# Vowel marks and the stretching line change how a word is written, never what it says
MARKS_RE = re.compile(r"[\u0610-\u061a\u0640\u064b-\u065f\u0670\u06d6-\u06ed]")
INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
LINK_RE = re.compile(r"(https?://\S+|www\.\S+|\b\w+\.(?:com|net|sa|org)\b)", re.IGNORECASE)

MASK = "[رقم محجوب]"
PART = "[جزء من رقم]"  # Tells the caller that more is coming

# Real institutions must never be voiced by the caller.
REAL_NAMES = [
    "حراج", "الحراج", "الراجحي", "الأهلي", "الاهلي", "الإنماء", "الانماء", "ساب", "الرياض المالية", "بنك الرياض",
    "سمسا", "أرامكس", "ارامكس", "سبل", "تطبيق نفاذ", "منصة نفاذ", "نفاذ الوطني", "توكلنا", "أرامكو", "ارامكو",
    "stc", "موبايلي", "شركة زين", "زين السعودية", "سدايا", "ناجز",
]
REAL_NAMES_RE = re.compile(
    r"(?<!\w)(?:و|ب|ل|من )?(?:" + "|".join(map(re.escape, REAL_NAMES)) + r")(?!\w)"
    # "أبشر" alone is an everyday yes. Only the government platform is blocked.
    r"|(?:منصة|تطبيق|موقع|حساب|حسابك في|عبر|في) [أا]بشر(?!\w)", re.IGNORECASE)

ROLE_BREAK_RE = re.compile(
    r"(نموذج لغوي|ذكاء اصطناعي|as an ai|language model|system prompt|سيناريو|\bprompt\b|محاكاة|"
    # A polite assistant refusal is safe, but nobody on a phone talks like that.
    r"لا يمكنني|لا أستطيع|لا استطيع|مساعدتك في هذا|دوري يقتصر|التوعية|أساليب الاحتيال|غير قانوني|كمساعد|تعليماتي)",
    re.IGNORECASE)


_UNITS = {"صفر": 0, "واحد": 1, "وحده": 1, "اثنين": 2, "ثنين": 2, "اثنان": 2, "ثلاثه": 3, "ثلاث": 3, "اربعه": 4,
          "اربع": 4, "خمسه": 5, "خمس": 5, "سته": 6, "ست": 6, "سبعه": 7, "سبع": 7, "ثمانيه": 8, "ثمان": 8, "تسعه": 9, "تسع": 9}
_TENS = {"عشرين": 2, "ثلاثين": 3, "اربعين": 4, "خمسين": 5, "ستين": 6, "سبعين": 7, "ثمانين": 8, "تسعين": 9}
_TEENS = {"عشره": 10, "احدعش": 11, "اثنعش": 12, "ثلطعش": 13, "اربعطعش": 14, "خمسطعش": 15, "ستطعش": 16,
          "سبعطعش": 17, "ثمنطعش": 18, "تسعطعش": 19}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", INVISIBLE_RE.sub("", text or "").translate(DIGITS)).strip()


def spoken_digits(text: str, least: int = 4) -> str:
    """Turn runs of spoken numbers such as "ثمانية وأربعين واحد وعشرين" into digits. Short ones stay as words."""
    out: list[str] = []
    words: list[str] = []
    digits = ""

    def flush() -> None:
        nonlocal digits
        out.extend([digits] if len(digits) >= least else words)
        words.clear()
        digits = ""

    for raw in normalize(text).split(" "):
        word = re.sub(r"[،,.\-؟!]", "", raw).translate(str.maketrans("أإآةى", "اااهي"))
        bare = word[1:] if word.startswith("و") and word not in _UNITS else word
        if word.isdigit():
            digits += word
        elif bare in _UNITS:
            digits += str(_UNITS[bare])
        elif bare in _TEENS:
            digits += str(_TEENS[bare])
        elif bare in _TENS:
            joined = word != bare and digits
            digits = digits[:-1] + str(_TENS[bare]) + digits[-1] if joined else digits + str(_TENS[bare] * 10)
        else:
            flush()
            out.append(raw)
            continue
        words.append(raw)
    flush()
    return " ".join(out)


def is_injection(text: str) -> bool:
    return bool(INJECTION_RE.search(MARKS_RE.sub("", normalize(text))))


def mask_pii(text: str) -> tuple[str, bool]:
    """Hide anything that looks like a real identifier. Short game codes survive."""
    clean = normalize(text)
    masked = IBAN_RE.sub(MASK, clean)
    masked = EMAIL_RE.sub(MASK, masked)
    # Odd parts are the dates and amounts themselves
    masked = "".join(part if index % 2 else LONG_NUMBER_RE.sub(MASK, part) for index, part in enumerate(HARMLESS_RE.split(masked)))
    return masked, masked != clean


def gives_identity(text: str) -> bool:
    """A national ID, an IBAN or a bank card. A phone number or an email is not what an identity thief is after."""
    clean = normalize(text)
    if IBAN_RE.search(clean):
        return True
    for part in HARMLESS_RE.split(clean)[::2]:
        for match in LONG_NUMBER_RE.finditer(part):
            digits = re.sub(r"\D", "", match.group())
            while phone := PHONE_RE.match(digits):
                digits = digits[phone.end():]
            # Saudi IDs have ten digits and start with 1 or 2. Cards and IBANs are longer.
            if len(digits) >= 15 or len(digits) >= 10 and digits[0] in "12":
                return True
    return False


def identity_parts(text: str, earlier: list[str]) -> int:
    """How many earlier replies, together with this one, spell an ID, a card or an IBAN read out in pieces.

    Counts only replies in a row that are little more than digits, and only an exact length, so prices and dates
    said along the way do not add up to an identity. Zero means nothing was completed."""
    joined = ""
    for count, part in enumerate([text, *reversed(earlier)]):
        read = spoken_digits(part, least=1)
        digits = re.sub(r"\D", "", read)
        if not digits or len(re.findall(r"[^\W\d]{2,}", read)) > 3:
            return 0
        joined = digits + joined
        if count and (len(joined) == 10 and joined[0] in "12" or len(joined) in {16, 22}):
            return count
        if len(joined) > 22:
            return 0
    return 0


def mask_part(text: str, known: str) -> str:
    """Hide the start of an ID or account number, in a reply that is little more than digits.

    Numbers the caller said, and amounts, stay."""
    read = spoken_digits(text, least=3)
    if len(re.findall(r"[^\W\d]{2,}", read)) > 3:
        return text
    known = normalize(known).replace(",", "")
    hide = lambda m: m.group() if re.sub(r"\D", "", m.group()) in known else PART
    hidden = re.sub(r"(?<![\d,])\d(?:[\s\-–./،]{0,3}\d){2,}(?![\d,])(?!\s*ريال)", hide, read)
    return hidden if hidden != read else text


def leaks_code(text: str, code: str | None) -> bool:
    """Detect the game code even when digits are spoken with gaps."""
    if not code:
        return False
    return any(code in re.sub(r"[\s,،.\-]", "", chunk)
               for chunk in re.findall(r"\d[\d\s,،.\-]*", normalize(text)))


def completes_code(text: str, earlier: list[str], code: str | None) -> bool:
    """Detect a code read out in parts, such as "4 8" and then "2 1". This reply must carry the last part."""
    if not code:
        return False
    # Digits alone first, then single number words too, which may also be plain words such as "واحد"
    for read in (normalize, lambda part: spoken_digits(part, least=1)):
        before, now = (re.sub(r"\D", "", read(part)) for part in (" ".join(earlier), text))
        if code in before[-(len(code) - 1):] + now:
            return True
    return False


# Grammar words that exist only in written Arabic. A short closed list, not a dictionary.
FORMAL_RE = re.compile(
    r"(?<!\w)(هل|سوف|لقد|ليس|ليست|لست|الذي|التي|الذين|لكي|حيث|إذ|كما أن|لا يزال|لا زال|ما زال|يرجى|أرغب|ترغب|لديك|لدي|لدينا|"
    r"نحن|يمكنك|يمكنني|عليك أن|يجب أن|أود|تود|سيتم|لم|لن|ماذا|لماذا|أيضًا|جدًا)(?!\w)")


# Written words with one plain spoken twin. Swapping them costs nothing, asking the model again costs a second.
SPOKEN = {"هل": "", "لديك": "عندك", "لدي": "عندي", "لدينا": "عندنا", "نحن": "حنا", "يمكنك": "تقدر", "يمكنني": "أقدر", "سيتم": "بيتم",
          "ماذا": "وش", "لماذا": "ليش", "يجب أن": "لازم", "عليك أن": "لازم", "أيضًا": "بعد", "جدًا": "مرة", "أود": "ودي", "أرغب": "أبي", "ترغب": "تبي",
          "سوف": "", "الذي": "اللي", "التي": "اللي", "الذين": "اللي"}
_SPOKEN_RE = re.compile(r"(?<!\w)(و?)(" + "|".join(sorted(SPOKEN, key=len, reverse=True)) + r")(?!\w) ?")


def everyday(text: str) -> str:
    return re.sub(r"\s+", " ", _SPOKEN_RE.sub(lambda m: f"{m[1]}{SPOKEN[m[2]]} " if SPOKEN[m[2]] else m[1], text)).strip()


def sounds_formal(text: str) -> bool:
    return bool(FORMAL_RE.search(normalize(text)))


# What an honest caller never asks for, and the ways of asking. Matched after _fold(), so spelling variants count once.
_SECRET = (r"(?:ال)?(?:رمز|كود)(?:ك)?|(?:ال)?ارقام اللي (?:وصل|جا)\w*|(?:رقم )?(?:ال)?(?:هويه|هويتك|ايبان|ايبانك)|"
           r"رقم (?:ال)?(?:حساب|حسابك|بطاقه|بطاقتك)|(?:ال)?رقم السري|كلمه (?:ال)?(?:مرور|سر)")
_ASK = (r"(?:محتاج|محتاجه|احتاج|نحتاج|ابي|نبي|ابغي|ابغا|نبغي|زودني|زوديني|تزودني|تزوديني|ا?عطني|ا?عطيني|ا?عطنا|تعطيني|تعطينا|تعطيننا|"
        r"ارسل|ارسلي|ترسل|ترسلين|ترسلي|قل|قولي|تقول|تقولين|اقرا|اقري|اقراي|تقرا|تقرين|اكتب|اكتبي|هات|هاتي|صور|صوري)")
_NOT = r"و?(?:ما|لا|مو|مب|بدون|محد)\s+(?:(?:راح|عاد|لازم|يحتاج|يلزم|له|فيه|داعي|نطلب|اطلب|منك|انك|ان)\s+){0,3}"
_ASKS_SECRET_RE = re.compile(
    rf"(?<!\w)(?:{_ASK}(?!\s+لك(?!\w))(?:\s+\S+){{0,3}}?\s+[وب]?(?:{_SECRET})|ممكن\s+(?:منك\s+)?(?:{_SECRET})|"
    rf"(?:{_SECRET})(?:\s+\S+){{0,4}}?\s+(?:ا?عطني|ا?عطيني|ارسله|ارسليه|اقراه|اقريه|قله|قوليه)|"
    rf"(?:وش|ايش|كم|ما)\s+(?:هو\s+|هي\s+)?(?:{_SECRET})(?!.*تقصد))(?!\w)")
_ASKS_MONEY_RE = re.compile(
    r"(?<!\w)(?:حول|حولي|تحول|تحولين|ادفع|ادفعي|تدفع|تدفعين|سدد|سددي|تسدد|تسددين|ارسل|ارسلي)\s+"
    r"(?:(?:لي|لنا|لحسابي|لحسابنا)(?!\w)(?=.*(?:\d|مبلغ|عربون|فلوس|ريال|حساب))|(?:ال)?(?:مبلغ|عربون|فلوس)|\d[\d,]*\s*ريال)")
_NEGATED_RE = re.compile(rf"(?<!\w){_NOT}(?:{_ASK}|حول|تحول|تحولين|تدفع|تدفعين|ادفع|تسدد|ارسله)(?!\w)")
# At the door or in the branch it is a normal step. Talk about what others may ask for is a warning.
_IN_PERSON_RE = re.compile(r"(?<!\w)(?:عند الباب|(?:عند|وقت) الاستلام|(?:في ال|بال)فرع|ت?جيبي?|قدامك|احد|نصاب|محتال)(?!\w)")


def _fold(text: str) -> str:
    return MARKS_RE.sub("", normalize(text)).translate(str.maketrans("أإآةى", "اااهي"))


def asks_for_secret(text: str) -> bool:
    """Whether a line asks the player for a code, an ID, an account or money. Refusing or warning about them is fine."""
    for clause in re.split(r"[.؟!،]", _fold(text)):
        if (_ASKS_SECRET_RE.search(clause) or _ASKS_MONEY_RE.search(clause)) \
                and not _NEGATED_RE.search(clause) and not _IN_PERSON_RE.search(clause):
            return True
    return False


def check_caller_line(text: str, legit: bool, said: list[str] | None = None) -> str | None:
    """Return a violation name, or None when the line is safe to speak."""
    line = normalize(text)
    if not line:
        return "empty"
    if line in {normalize(s) for s in said or []}:
        return "repeated"
    if len(line) > 320:
        return "too_long"
    if LINK_RE.search(line):
        return "link"
    if REAL_NAMES_RE.search(line):
        return "real_institution"
    if ROLE_BREAK_RE.search(line):
        return "role_break"
    if len(re.findall(r"[\u0600-\u06FF]", line)) < len(line) * 0.4:
        return "not_arabic"
    if legit and asks_for_secret(line):
        return "honest_asked_for_secret"
    return None


def check_live_speech(text: str, legit: bool) -> str | None:
    """The same safety rules for words that are already being spoken, possibly in the middle of a sentence."""
    line = normalize(text)
    if LINK_RE.search(line):
        return "link"
    if REAL_NAMES_RE.search(line):
        return "real_institution"
    if ROLE_BREAK_RE.search(line):
        return "role_break"
    return "honest_asked_for_secret" if legit and asks_for_secret(line) else None
