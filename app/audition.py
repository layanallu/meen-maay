"""One sentence from every voice, for the host to choose by ear. Each is recorded once and kept, so hearing it again is free."""

import array
import asyncio
import base64
import hashlib
import io
import json
import math
import time
import uuid
import wave

import websockets

from . import config, live, minutes, scenarios, voices

LINE = "يا هلا، شلونك؟ الجو اليوم يجنن، وقلت أدق عليك قبل لا أطلع من الدوام."
COURIER = "هالو مدام، أنا رفيق، ديليفري. أنا الهين عند مسجد، بيت وين؟"
QUIET = 1.0  # Seconds without sound after which the sentence is over
LONGEST = 15
_locks: dict[str, asyncio.Lock] = {}


class Failed(RuntimeError):
    """The reason is one of those the trial page knows."""


def _start(name: str) -> dict:
    courier = name.startswith("rafiq")
    line = COURIER if courier else LINE
    speech = scenarios.load_all()["delivery_real"]["callers"][0]["speech"] if courier else live.SAUDI
    return {"type": "session.start", "session": {
        "model": config.LIVE_MODEL,
        "instructions": f"هذي تجربة صوت. {speech}\nقل الجملة اللي تنطلب منك بالضبط مرة وحدة، بصوت مكالمة عادية، وبعدها اسكت ولا تقول شي.",
        "audio": {"format": {"type": "audio/pcm", "rate": live.RATE}, "output": {"voice": voices.sent(name)}},
        "input": [{"type": "message", "role": "developer", "content": [{"type": "input_text", "text": f"قل الحين: «{line}»"}]}]}}


def _loud(sound: bytes) -> bool:
    samples = array.array("h", sound[:len(sound) // 2 * 2])[::8]
    return bool(samples) and math.sqrt(sum(s * s for s in samples) / len(samples)) > 150


async def _silence(line) -> None:
    """The model expects a microphone that stays open."""
    quiet = base64.b64encode(bytes(live.RATE * 2 // 25)).decode()
    while True:
        await line.send(json.dumps({"type": "session.input_audio.append", "audio": quiet}))
        await asyncio.sleep(0.04)


async def _listen(line) -> bytes:
    sound, spoken, began = bytearray(), 0.0, time.monotonic()
    while time.monotonic() - began < LONGEST and not (spoken and time.monotonic() - spoken > QUIET):
        try:
            event = json.loads(await asyncio.wait_for(line.recv(), 0.25))
        except TimeoutError:
            continue
        if event.get("type") == "session.output_audio.delta":
            piece = base64.b64decode(event["delta"])
            sound += piece
            if _loud(piece):
                spoken = time.monotonic()
        elif event.get("type") == "error":
            raise Failed(live.reason(event.get("error") or {}))
        elif event.get("type") == "session.closed":
            break
    if not spoken:
        raise Failed("down")
    return bytes(sound)


async def _record(name: str) -> bytes:
    with minutes.trial(f"voice-{uuid.uuid4().hex}") as bill:
        started = None
        try:
            async with websockets.connect(config.LIVE_URL, additional_headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                                          max_size=4_000_000, open_timeout=10, close_timeout=2) as line:
                started = time.monotonic()
                await line.send(json.dumps(_start(name)))
                while (first := json.loads(await asyncio.wait_for(line.recv(), 15))).get("type") != "session.started":
                    if first.get("type") in {"error", "session.closed"}:
                        started = None
                        raise Failed(live.reason(first.get("error") or {}))
                feeding = asyncio.create_task(_silence(line))
                try:
                    return await _listen(line)
                finally:
                    feeding.cancel()
                    await asyncio.gather(feeding, return_exceptions=True)
                    bill["used"] = await live.last_bill(line)
        except websockets.InvalidStatus as exc:
            raise Failed(live.refusal(exc)) from exc
        except (websockets.WebSocketException, OSError, TimeoutError) as exc:
            raise Failed("down") from exc
        finally:
            bill["used"] = max(bill["used"], time.monotonic() - started) if started else 0


async def sample(name: str) -> bytes:
    """A WAV file of this voice saying the sentence."""
    about = json.dumps(_start(name), ensure_ascii=False)
    path = config.DB_PATH.parent / "samples" / f"{name}-{hashlib.sha256(about.encode()).hexdigest()[:12]}.wav"
    async with _locks.setdefault(name, asyncio.Lock()):
        if path.exists():
            return path.read_bytes()
        sound = await _record(name)
        out = io.BytesIO()
        with wave.open(out, "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(live.RATE)
            file.writeframes(sound)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(out.getvalue())
        return out.getvalue()
