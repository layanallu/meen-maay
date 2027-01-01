"""Cloud speech through Groq: Saudi voices out, Whisper in. Falls back to the browser when unavailable."""

import array
import asyncio
import hashlib
import io
import math
import re
import time
import wave

import httpx

from . import config, guards, llm, store

BASE = "https://api.groq.com/openai/v1/audio"
TTS_MODEL = "canopylabs/orpheus-arabic-saudi"
STT_MODELS = ["whisper-large-v3", "whisper-large-v3-turbo"]  # The second is used when the first is blocked
VOICES = {"male": ["fahad", "sultan", "abdullah"], "female": ["noura", "lulwa", "aisha"]}
MAX_INPUT = 200
# Short lines the interface says by itself. Cached on disk after the first use.
FILLERS = {"hello": "ألو؟ تسمعني؟", "wait": "لحظة معي.", "again": "ألو؟ الصوت يقطع، ما سمعتك."}
# Whisper tends to invent these on near-silent audio.
PHANTOM_RE = re.compile(r"(اشتركوا في القناة|ترجمة نانسي|نانسي قنقر|شكرا للمشاهدة|شكرًا للمشاهدة|موسيقى)")
_paused: dict[str, float] = {}
_why: dict[str, str] = {}
_resting: dict[str, float] = {}  # Listening models over their limit, skipped until it clears
# Whisper follows the spelling and words of its hint, which steers it to dialect instead of the nearest formal word
DIALECT = "مكالمة جوال باللهجة السعودية: وش تبي؟ لا ما بعطيك. مين معي؟ ليه؟ طيب خلاص. يعطيك العافية، مع السلامة."
LOST = 0.35  # Below this the words are noise, and asking again is kinder than answering them
GOODBYE_MISHEARD_RE = re.compile(r"(?<!\w)ما السلامة?(?!\w)")
TRIES = {"tts": 2, "stt": 1}  # Speech recognition moves to the other model instead of trying again
TIMEOUT = {"tts": 9, "stt": 4}  # Seconds. A second try is better than a long silence


class VoiceError(RuntimeError):
    retry: float = 0  # Seconds until the limit clears, when the service says so


def _key() -> str:
    return config.PROVIDERS["groq"]["key"]


def ready(kind: str) -> bool:
    return bool(_key()) and _paused.get(kind, 0) <= time.monotonic()


def voice_for(caller: str, gender: str) -> str:
    """The same character always gets the same voice."""
    options = VOICES[gender]
    return options[sum(map(ord, caller)) % len(options)]


def _explain(response: httpx.Response) -> str:
    try:
        error = response.json()["error"]
        # Groq names the limit in its message: requests or tokens, per minute or per day.
        kind = re.search(r"\b(RPM|RPD|TPM|TPD)\b", str(error.get("message")))
        return f"http {response.status_code} {error.get('code') or ''} {kind.group(1) if kind else ''}".strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        return f"http {response.status_code}"


async def _send(call_id: str, kind: str, path: str, **request) -> httpx.Response:
    if not ready(kind):
        raise _failure(_why.get(kind, "http 401"), _paused.get(kind, 0) - time.monotonic())
    error = ""
    for attempt in range(TRIES[kind]):
        started = time.perf_counter()
        try:
            response = await llm._client().post(f"{BASE}/{path}", timeout=TIMEOUT[kind],
                                                headers={"Authorization": f"Bearer {_key()}"}, **request)
            if response.status_code == 200:
                store.log(call_id, "voice", kind, int((time.perf_counter() - started) * 1000), _quota(response))
                return response
            error = _explain(response)
        except httpx.HTTPError as exc:
            response, error = None, type(exc).__name__
        store.log(call_id, "voice", "error", int((time.perf_counter() - started) * 1000),
                  {"provider": f"Groq {kind}", "error": error})
        if response is None or response.status_code >= 500:
            continue
        if response.status_code == 429 and attempt == 0 and 0 < _seconds(response) <= 3:
            await asyncio.sleep(_seconds(response))
            continue
        if response.status_code == 429 and 0 < _seconds(response) <= 15:
            # A per-minute limit. The interface waits it out as a weak line.
            raise _failure(error, _seconds(response))
        # A daily limit says when it clears. Unaccepted terms or a bad key need a person.
        pause = min(_seconds(response) or 30, 3600) if response.status_code == 429 else 300
        _paused[kind], _why[kind] = time.monotonic() + pause, error
        raise _failure(error, _seconds(response) if response.status_code == 429 else 0)
    raise VoiceError(error)


def _failure(error: str, seconds: float) -> VoiceError:
    failed = VoiceError(error)
    failed.retry = max(0, seconds) if "429" in error else 0
    return failed


def blocked() -> dict | None:
    """A voice that is known to be out, so a call does not start only to die in the middle."""
    if not _key() or ready("tts"):
        return None
    return {"error": _why.get("tts", ""), "seconds": max(0, round(_paused["tts"] - time.monotonic()))}


def _quota(response: httpx.Response) -> dict:
    """What is left of today's quota, as reported by the service."""
    found = {}
    for name, left, limit in (("", "remaining-requests", "limit-requests"), ("tokens_", "remaining-tokens", "limit-tokens")):
        try:
            found |= {f"{name}left": int(response.headers[f"x-ratelimit-{left}"]), f"{name}of": int(response.headers[f"x-ratelimit-{limit}"])}
        except (KeyError, ValueError, AttributeError):
            pass
    return found


def _cut_short(audio: bytes, text: str) -> bool:
    """The voice model sometimes returns silence or stops after the first word."""
    try:
        with wave.open(io.BytesIO(audio)) as sound:
            if sound.getsampwidth() != 2:
                return False
            data = sound.readframes(sound.getnframes())
            seconds = len(data) / 2 / sound.getnchannels() / sound.getframerate()
    except (wave.Error, EOFError):
        return False
    samples = array.array("h", data[:len(data) // 2 * 2])[::16]
    loudness = math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0
    return seconds < len(text) * 0.028 or loudness < 40


def _seconds(response: httpx.Response) -> float:
    try:
        return float(response.headers.get("retry-after", 0))
    except ValueError:
        return 0


def _chunks(text: str) -> list[str]:
    """Split long lines at punctuation to respect the model's input limit."""
    parts, current = [], ""
    for piece in re.findall(r"[^.؟!،]+[.؟!،]*\s*", text) or [text]:
        while len(piece) > MAX_INPUT:
            cut = piece.rfind(" ", 0, MAX_INPUT)
            cut = cut if cut > 0 else MAX_INPUT
            parts.append((current + piece[:cut]).strip() if len(current) + cut <= MAX_INPUT else piece[:cut].strip())
            current, piece = "", piece[cut:]
        if len(current) + len(piece) > MAX_INPUT:
            parts.append(current.strip())
            current = ""
        current += piece
    return [p for p in [*parts, current.strip()] if p]


def pieces(text: str) -> list[str]:
    """Split a long line once, so the first half plays while the second is still being made."""
    if len(text) < 80:  # The voice service allows ten requests a minute, so short lines stay whole
        return [text]
    cuts = [m.end() for m in re.finditer(r"[.؟!،]\s+", text) if 25 <= m.end() <= len(text) - 20]
    if not cuts:
        return [text]
    cut = min(cuts, key=lambda c: abs(c - len(text) * 0.4))
    return [text[:cut].strip(), text[cut:].strip()]


def _join(files: list[bytes]) -> bytes:
    if len(files) == 1:
        return files[0]
    out = io.BytesIO()
    with wave.open(out, "wb") as target:
        for index, data in enumerate(files):
            with wave.open(io.BytesIO(data)) as source:
                if index == 0:
                    target.setparams(source.getparams())
                target.writeframes(source.readframes(source.getnframes()))
    return out.getvalue()


_ONES = ["", "واحد", "اثنين", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة", "أحدعش", "اثنعش",
         "ثلطعش", "أربعطعش", "خمسطعش", "ستطعش", "سبعطعش", "ثمنطعش", "تسعطعش"]
_TENS = ["", "", "عشرين", "ثلاثين", "أربعين", "خمسين", "ستين", "سبعين", "ثمانين", "تسعين"]
_HUNDREDS = ["", "مية", "ميتين", "ثلاثمية", "أربعمية", "خمسمية", "ستمية", "سبعمية", "ثمانمية", "تسعمية"]


def number_words(value: int) -> str:
    """Numbers the way they are said on the phone: 2500 becomes "ألفين وخمسمية"."""
    if value == 0:
        return "صفر"
    parts = []
    thousands, rest = divmod(value, 1000)
    if thousands:
        parts.append({1: "ألف", 2: "ألفين"}.get(thousands) or
                     f"{number_words(thousands).removesuffix('ة')} {'آلاف' if thousands <= 10 else 'ألف'}")
    hundreds, rest = divmod(rest, 100)
    if hundreds:
        parts.append(_HUNDREDS[hundreds])
    if 0 < rest < 20:
        parts.append(_ONES[rest])
    elif rest:
        tens, ones = divmod(rest, 10)
        parts += [w for w in (_ONES[ones], _TENS[tens]) if w]
    return " و".join(parts)


def speakable(text: str) -> str:
    """Spell out numbers for the voice model, which reads digits unreliably."""
    text = guards.normalize(text)

    def words(match: re.Match) -> str:
        digits = match.group(2).replace(",", "")
        if len(digits) > 6:
            return match.group(0)
        said = number_words(int(digits))
        # "ثلاث شهور" but "ثلاثة ريال"
        if 3 <= int(digits) <= 10 and re.match(r"\s+(?!ريال)[\u0621-\u064A]", text[match.end():]):
            said = said.removesuffix("ة")
        return ("ب" if match.group(1) else "") + said

    return re.sub(r"((?<!\w)ب(?:\u0640\s*)?)?(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(?!\d|[.,]\d)", words, text)


async def speak(call_id: str, text: str, voice: str) -> bytes:
    text = speakable(text)
    folder = config.DB_PATH.parent / "voice"
    path = folder / f"{hashlib.sha256(f'{TTS_MODEL}|{voice}|{text}'.encode()).hexdigest()[:24]}.wav"
    if path.exists():
        return path.read_bytes()
    files = []
    for chunk in _chunks(text):
        for attempt in range(2):
            audio = (await _send(call_id, "tts", "speech", json={
                "model": TTS_MODEL, "voice": voice, "input": chunk, "response_format": "wav"})).content
            if not _cut_short(audio, chunk):
                break
            store.log(call_id, "voice", "error", 0, {"provider": "Groq tts", "error": "empty audio"})
        else:
            raise VoiceError("empty audio")
        files.append(audio)
    audio = _join(files)
    folder.mkdir(parents=True, exist_ok=True)
    path.write_bytes(audio)
    return audio


def forget(days: int) -> None:
    """Delete saved voice files older than this many days. Their lines may hold a player's name."""
    for path in (config.DB_PATH.parent / "voice").glob("*.wav"):
        if path.stat().st_mtime < time.time() - days * 86400:
            path.unlink(missing_ok=True)


def _read(data: dict) -> tuple[str, float | None, float]:
    """Text, confidence, and how silent the clip sounds."""
    segments = data.get("segments") or []
    scores = [s["avg_logprob"] for s in segments if isinstance(s.get("avg_logprob"), (int, float))]
    return (guards.normalize(data.get("text", "")), round(math.exp(min(0, sum(scores) / len(scores))), 2) if scores else None,
            min((s.get("no_speech_prob", 0) for s in segments), default=0))


async def _listen(call_id: str, audio: bytes, mime: str, model: str, hint: str) -> dict:
    kind = next((k for k in ("webm", "mp4", "ogg", "wav") if k in mime), "webm")
    data = {"model": model, "language": "ar", "response_format": "verbose_json", "temperature": "0"}
    return (await _send(call_id, "stt", "transcriptions", files={"file": (f"reply.{kind}", audio, mime)},
                        data=data | ({"prompt": hint[:350]} if hint else {}))).json()


async def _whisper(call_id: str, audio: bytes, mime: str, context: str) -> tuple[str, float | None, float, str]:
    awake = [m for m in STT_MODELS if _resting.get(m, 0) <= time.monotonic()] or list(STT_MODELS)
    for model in awake:
        try:
            return *_read(await _listen(call_id, audio, mime, model, f"{DIALECT} {context}")), model
        except VoiceError as exc:
            if "429" in str(exc) and len(STT_MODELS) > 1:
                # A daily limit opens for a single request now and then, so it is left alone for longer
                _resting[model] = time.monotonic() + max(exc.retry, 600 if re.search(r"RPD|TPD", str(exc)) else 30)
            if model == awake[-1] or re.search(r"http 401|http 402", str(exc)):
                raise
            if re.search(r"http (400|403|404)", str(exc)):  # Blocked for good. Slow or busy models stay on the list
                STT_MODELS.remove(model)
            _paused.pop("stt", None)
    raise VoiceError("empty")


async def transcribe(call_id: str, audio: bytes, mime: str, context: str = "") -> tuple[str, float | None]:
    """What the player said, from one model. The smaller Whisper answers only when the main one is unavailable.

    The context (player name and the caller's last line) helps with names and topic words.
    """
    text, confidence, silence, _ = await _whisper(call_id, audio, mime, context)
    text = GOODBYE_MISHEARD_RE.sub("مع السلامة", text)
    # On near silence Whisper may repeat its own hint. People also repeat a greeting back, so matching words
    # alone prove nothing: the clip must sound empty too.
    echo = "باللهجة السعودية" in text or (silence > 0.5 and len(text) > 12 and text.strip(" .؟") in guards.normalize(f"{DIALECT} {context}"))
    if not text or (confidence or 1) < LOST or silence > 0.92 or echo or PHANTOM_RE.search(text):
        store.log(call_id, "voice", "unclear", 0, {"text": re.sub(r"\d{3,}", guards.PART, guards.mask_pii(text)[0])[:80] or "صمت"})
        return "", None
    return text[:config.MAX_TEXT], confidence
