"""Time every configured model on the same caller line: python -m app.check [provider|voice] [tries]

Sends small real requests, so it uses a little quota or credit.
"""

import asyncio
import statistics
import sys
import time
from collections import Counter

from . import agents, config, guards, llm, scenarios, store, voice

PLAYER_LINE = "طيب ليش تبي الرمز؟ وش يضمن لي إنك من البنك؟"
HINTS = {"http 401": "wrong key", "http 403": "key has no access", "http 404": "wrong model name",
         "http 429": "quota reached", "http 400": "request or key rejected"}
STATE = {"id": "check", "name": "سارة", "tactic": "authority", "legit": False}


def _summary(times: list[float], tries: int) -> str:
    if not times:
        return "no replies"
    return (f"answered {len(times)}/{tries}, median {statistics.median(times):.1f}s, "
            f"fastest {min(times):.1f}s, slowest {max(times):.1f}s")


async def _time(ask, tries: int) -> tuple[list[float], str]:
    times, last = [], ""
    for _ in range(tries):
        started = time.perf_counter()
        try:
            last = await ask()
            times.append(time.perf_counter() - started)
            print(f"  {times[-1]:.1f}s")
        except llm.LLMError as exc:
            print(f"  FAILED after {time.perf_counter() - started:.1f}s: {exc} {HINTS.get(str(exc), '')}".rstrip())
            if str(exc) in HINTS:
                break
    return times, last


async def _check_voice() -> None:
    """Speak one line, then transcribe the result, to prove both directions work."""
    if not voice.ready("tts"):
        print("Voice needs GROQ_API_KEY in .env.")
        return
    try:
        started = time.perf_counter()
        audio = await voice.speak("check", "ألو، السلام عليكم. معك البنك.", "fahad")
        print(f"Voice out | {voice.TTS_MODEL}\n  {time.perf_counter() - started:.1f}s, {len(audio) // 1024} KB")
        started = time.perf_counter()
        text, _ = await voice.transcribe("check", audio, "audio/wav")
        print(f"Voice in | {voice.STT_MODELS[0]}\n  {time.perf_counter() - started:.1f}s, heard: {text}")
    except voice.VoiceError as exc:
        print(f"  FAILED: {exc}")
        if "terms" in str(exc):
            print("  Open https://console.groq.com/playground?model=canopylabs%2Forpheus-arabic-saudi "
                  "and accept the model terms once.")


async def main() -> None:
    if "voice" in sys.argv[1:]:
        await _check_voice()
        return
    only = next((a for a in sys.argv[1:] if not a.isdigit()), None)
    tries = min(max(next((int(a) for a in sys.argv[1:] if a.isdigit()), 1), 1), 5)
    ready = [n for n, p in config.PROVIDERS.items() if p["key"] and only in (None, n)]
    if not ready:
        print("No API key found for that. Check .env first.")
        return
    card = scenarios.cast("bank_scam", "سارة")
    messages = [
        {"role": "system", "content": agents._caller_prompt(STATE, card)},
        {"role": "user", "content": "ألو"},
        {"role": "assistant", "content": card["opening"]},
        {"role": "user", "content": PLAYER_LINE},
    ]
    in_game = config.LLM_TIMEOUT
    for name in ready:
        config.LLM_TIMEOUT = 30
        for slot in llm._slots(name):
            print(f"\n{slot['label']} | {slot['model']}")
            payload = llm._payload(slot, messages, 110, config.TEMPERATURE)
            times, line = await _time(lambda: llm._ask(STATE, "caller", slot, payload), tries)
            print(f"  {_summary(times, tries)}")
            if line:
                print(f"  reply: {line}")
                print(f"  guard: {guards.check_caller_line(line.replace('[انتهى]', ''), False) or 'passed'}")
    config.LLM_TIMEOUT = in_game
    if not config.LLM_CHAIN:
        return
    print(f"\nAs in the game | {' > '.join(s['model'] for s in llm._candidates(None, False))}")
    since = time.time()
    times, _ = await _time(lambda: llm.chat(STATE, "caller", messages, 110), tries)
    winners = Counter(e["detail"]["model"] for e in store.events("check")
                      if e["kind"] == "llm" and e["created"] >= since)
    print(f"  {_summary(times, tries)}")
    print(f"  answered by: {', '.join(f'{m} x{c}' for m, c in winners.items()) or '-'}")


if __name__ == "__main__":
    asyncio.run(main())
