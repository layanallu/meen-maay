"""Readable call logs for review. Print recent ones with: python -m app.logs 3"""

import sys
from collections import Counter
from datetime import datetime, timedelta

from . import agents, config, store

OUTCOMES = {"caught": "كشفه", "lucky": "سلم بالصدفة", "fooled": "انخدع",
            "wronged": "ظلم متصل صادق", "trusted_right": "وثق صح", "dropped": "انطفى الجوال"}
VOICE_ERRORS = {"empty audio": "الصوت وصل فاضي أو مقطوع، وانطلب مرة ثانية"}
RATINGS = {"real": "كأنها حقيقية", "almost": "شوي", "fake": "واضح إنها تمثيل"}


def _sent(message: dict) -> str:
    copy = message.get("copy", 1)
    return f"    المنفذ: أرسل رسالة ({message['type']}) من {message['from']}" + (f"، المرة {copy}" if copy > 1 else "")


def _clock(seconds: int | None) -> str:
    return "-" if seconds is None else f"{seconds // 60}:{seconds % 60:02d}"


def _seconds(values: list[int]) -> str:
    if not values:
        return "-"
    return f"{sum(values) / len(values) / 1000:.1f}s متوسط، {max(values) / 1000:.1f}s أعلى"


HUNG_UP = {"hangup": "اللاعب", "caller": "المتصل", "time": "خلص وقت المكالمة", "silent": "المتصل، لأنه ما سمع أحد", "gone": "انقطع الخط", "left": "الصفحة تقفلت"}
HANDED = {"early": "ما أرسل شي، لأن اللاعب للحين ما فهم السالفة أو ما وافق", "late": "تأخر، فقلنا للمتصل يكمل بدونها", "failed": "ما قدر يرسل"}


def _live(state: dict, events: list[dict]) -> list[str]:
    """A live call has no fixed rounds, so everything is written by the clock."""
    began = state.get("answered") or state["created"]
    lines = [(turn["at"], f"[{_clock(turn['at'])}] {state['card']['caller'] if turn['who'] == 'caller' else state['name']}: {turn['text']}")
             for turn in state["turns"]]
    for event in events:
        detail, at, text = event["detail"], max(0, int(event["created"] - began)), ""
        if event["kind"] == "sms":
            text = _sent(detail)
        elif event["kind"] == "answer" and detail.get("how") in HANDED:
            text = f"    المنفذ: {HANDED[detail['how']]}"
        elif event["kind"] == "output_blocked":
            text = f"    كلام انقطع ({detail['rule']}): {detail.get('text', '')}"
        elif event["kind"] == "error":
            text = f"    خطأ {detail.get('model', detail.get('provider', ''))} عند {event['agent']}: {detail.get('error', '')}"
        elif event["kind"] == "opened":
            text = f"    فتح {detail['app']}"
        elif event["agent"] == "watcher" and event["kind"] == "decision" and detail.get("hint"):
            text = f"    المراقب: {detail.get('mood', '')}. {detail['hint']}"
        if text:
            lines.append((at, f"{text} [{_clock(at)}]"))
    return [text for _, text in sorted(lines, key=lambda line: line[0])]


def render(state: dict) -> str:
    events, card = store.events(state["id"]), state["card"]
    of = lambda kind: [e for e in events if e["kind"] == kind]
    client = [e for e in events if e["agent"] == "client"]
    device = next((e["detail"] for e in client if e["kind"] == "device"), {})
    rating = next((e["detail"]["value"] for e in reversed(client) if e["kind"] == "rating"), None)
    waits = [e["ms"] for e in client if e["kind"] == "wait"]
    replies = [e["ms"] for e in of("llm") if e["agent"] == "caller"]
    usage = [e["detail"].get("usage") or {} for e in of("llm")]
    tokens_in = sum(u.get("prompt_tokens") or 0 for u in usage)
    tokens_out = sum(u.get("completion_tokens") or 0 for u in usage)
    counts = Counter(e["detail"]["model"] for e in of("llm"))
    models = [f"{model} ×{count}" for model, count in counts.most_common()]

    speech = [e["ms"] for e in of("tts")]
    hearing = [e["ms"] for e in of("stt")]

    out = [
        f"# مين معي؟ | {datetime.fromtimestamp(state['created']):%Y-%m-%d %H:%M} | {state['id'][:6]}",
        f"السيناريو: {state['scenario']} ({'صادق' if state['legit'] else 'نصاب'})، الأسلوب: "
        f"{agents.TACTIC_LABELS[state['tactic']]}",
        f"المتصل: {card['caller']}، {card['org']}. طبعه: {card['persona']}",
        f"النموذج: {'، '.join(models) or 'نصوص جاهزة'}",
        f"الجهاز: {device.get('browser', '-')}، المايك: {'مدعوم' if device.get('mic') else 'غير مدعوم'}، الصوت: {device.get('voice') or 'ما فيه'}",
        f"النتيجة: {OUTCOMES.get(state.get('outcome'), state['status'])}، انخدع عند: {_clock(state.get('fooled_at'))}، "
        f"إحساس اللاعب: {RATINGS.get(rating, '-')}",
        "",
        "## الأداء",
        f"انتظار اللاعب لين يسمع الرد: {_seconds(waits)}",
        f"الدور كامل داخل السيرفر: {_seconds([e['ms'] for e in of('turn')])}. رد نموذج المتصل: {_seconds(replies)}",
        f"توليد الصوت: {_seconds(speech)}. فهم كلام اللاعب: {_seconds(hearing)}",
        f"طلبات النموذج: {len(of('llm'))}، توكنز داخل: {tokens_in}، طالع: {tokens_out}",
        f"أخطاء: {len(of('error'))}، ردود مرفوضة: {len(of('output_blocked'))}، "
        f"محاولات تلاعب: {len(of('injection_blocked'))}",
        "",
        "## المكالمة",
    ]

    line = next((e["detail"] for e in reversed(events) if e["agent"] == "system" and e["kind"] == "line"), {})
    if state.get("live"):
        start, end = out.index("## الأداء") + 1, out.index("## المكالمة") - 1
        asked = Counter(e["agent"] for e in of("llm"))
        out[start:end] = [f"المدة: {_clock(int(state.get('live_seconds') or 0))}، مين قفل: {HUNG_UP.get(line.get('why'), line.get('why', '-'))}",
                          f"صوت المتصل: GPT-Live، {line.get('voice', '-')}",
                          f"طلبات الوكلاء: {'، '.join(f'{agent} ×{count}' for agent, count in asked.most_common()) or '-'}. "
                          f"توكنز داخل: {tokens_in}، طالع: {tokens_out}",
                          f"أخطاء: {len(of('error'))}، كلام انقطع: {len(of('output_blocked'))}، محاولات تلاعب: {len(of('injection_blocked'))}"]
        out += _live(state, events)
        events = [e for e in events if e["agent"] == "reviewer"]
    turns = state["turns"]
    if not state.get("live"):
        out.append(f"[0:00] {card['caller']}: {turns[0]['text']}")
    notes = {e["detail"].get("turn"): e["detail"] for e in events
             if e["agent"] == "watcher" and e["kind"] == "decision"}
    pending, index = [], 1
    for event in events:
        if event["kind"] != "turn":
            pending.append(event)
            continue
        if index + 1 >= len(turns) + 1:
            break
        heard = next((e["detail"] for e in pending if e["kind"] == "heard"), {})
        via = heard.get("via", "?")
        if heard.get("engine"):
            via += f" {heard['engine']}"
        if heard.get("confidence") is not None:
            via += f" {heard['confidence']:.2f}"
        out.append(f"[{_clock(turns[index]['at'])}] {state['name']} ({via}): {turns[index]['text']}")
        if index in notes:
            out.append(f"    المراقب: {notes[index]['mood']}. {notes[index]['hint']}")
            if notes[index].get("remember"):
                out.append(f"    الذاكرة: {'، '.join(notes[index]['remember'])}")
        for item in pending:
            detail = item["detail"]
            if item["kind"] == "sms":
                out.append(_sent(detail))
            if item["kind"] == "mic":
                out.append(f"    المايك ({detail['reason']}): أعلى صوت {detail['peak']}، ضجيج {detail['floor']}، {detail['device']}")
            if item["kind"] == "unclear":
                out.append(f"    تسجيل ما انفهم: {detail['text']}")
            if item["kind"] == "low_power":
                out.append(f"    نمط الطاقة المنخفضة بسبب: {detail['reason']}")
            if item["kind"] == "opened":
                out.append(f"    فتح {detail['app']} عند {_clock(detail['at'])}")
            if item["kind"] == "output_blocked":
                out.append(f"    رد مرفوض ({detail['rule']}): {detail.get('text', '')}")
            elif item["kind"] == "error":
                out.append(f"    خطأ {detail.get('model', detail['provider'])} عند {item['agent']}: {VOICE_ERRORS.get(detail['error'], detail['error'])}")
            elif item["agent"] == "guard" and item["kind"] != "passed":
                out.append(f"    الحماية: {item['kind']}")
        choice = next((e["detail"] for e in pending if e["agent"] == "caller" and e["kind"] == "decision"), {})
        if any(e["kind"] == "stayed" for e in pending):
            out.append("    كان بيقفل، بس شاف إنك لسا تكلمينه فكمّل")
        if choice.get("reading"):
            out.append(f"    المتصل فهمها: {choice['reading']}")
        source = choice.get("source", "guard")
        if choice.get("closing"):
            source += f"، ختام: {choice['closing']}"
        frozen = event["detail"].get("frozen", 0)
        if frozen >= 1:
            out.append(f"    الجهاز علّق {frozen} ثانية في هذا الرد. السبب من اللابتوب مو من النموذج")
        slow = [e for e in pending if e["kind"] == "outrun" and e["ms"] >= 3000]
        if slow:
            out.append(f"    تأخر وما رد: {slow[0]['detail']['model']} بعد {slow[0]['ms'] / 1000:.1f} ثانية")
        if index + 1 < len(turns):
            out.append(f"[{event['ms'] / 1000:.1f}s، {source}] {card['caller']}: {turns[index + 1]['text']}")
        pending, index = [], index + 2

    for item in pending:
        if item["kind"] == "sms":
            out.append(_sent(item["detail"]))
        if item["kind"] == "mic":
            d = item["detail"]
            out.append(f"    المايك ({d['reason']}): أعلى صوت {d['peak']}، ضجيج {d['floor']}، {d['device']}")
        elif item["kind"] == "unclear":
            out.append(f"    تسجيل ما انفهم: {item['detail']['text']}")
        elif item["kind"] == "low_power":
            out.append(f"    نمط الطاقة المنخفضة بسبب: {item['detail']['reason']}")

    if state.get("fault"):
        out += ["", f"انطفى الجوال بسبب: {state['fault']}"]
    if state.get("report"):
        out += ["", "## التقرير", f"الجملة: {state['report']['quote']}",
                f"السبب: {state['report']['why']}", f"النصيحة: {state['report']['tip']}"]
        for event in events:
            if event["agent"] == "reviewer" and event["kind"] == "decision":
                note = event["detail"]["note"]
                out.append(f"المراجع: {'اعتمد' if event['detail']['approved'] else 'رفض، ' + note}")
    return "\n".join(out) + "\n"


def save(state: dict) -> None:
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(state["created"]).strftime("%Y%m%d-%H%M%S")
    path = config.LOGS_DIR / f"{stamp}-{state['scenario']}-{state['id'][:6]}.txt"
    path.write_text(render(state), encoding="utf-8")


def forget(days: int) -> None:
    """Delete call logs older than this many days. The date is in the file name."""
    before = (datetime.now() - timedelta(days=days)).strftime("%Y%m%d-%H%M%S")
    for path in config.LOGS_DIR.glob("????????-??????-*.txt"):
        if path.name[:15] < before:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    files = sorted(config.LOGS_DIR.glob("*.txt"))[-count:]
    print("\n".join(f.read_text(encoding="utf-8") for f in files) or "No logs yet.")
