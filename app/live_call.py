"""The scored live call. GPT-Live is only the caller's ears and voice.

Everything else stays here: this code writes the conversation down, hides numbers before anything is saved, asks the
watcher what the player meant, lets the operator send messages through MCP, and steers the caller. No part waits for
another without a limit, and each one is told what really happened instead of guessing it.
"""

import asyncio
import base64
import json
import logging
import time
from datetime import datetime

import websockets
from fastapi import WebSocket, WebSocketDisconnect

from . import agents, config, director, graph, guards, insights, live, minutes, operator_agent, phone, scenarios, store

log = logging.getLogger("uvicorn.error")

TICK = 0.2
REPLY_OVER = 0.9  # Seconds without a new word before the player's reply counts as finished
LINE_OVER = 1.2
PAUSE = 0.35  # When the other side spoke in a pause this long, what comes after it is a new turn
BYE = 2.5  # After his goodbye the caller waits this long, in case the player goes on
STUCK = 15  # An ending that was decided but never spoken
PATIENT = 30  # The same, for a player who writes with the microphone off
SILENT = 15  # Then he asks "hello?", and hangs up after the same time again
GONE = 10  # No sound at all from the page: it was closed, or the phone put it to sleep
SHOWN = 12  # The page normally says when a message shows up. Without that, he is told to ask
ANSWER_SOON = 4  # He asked for something and still hears nothing, so he learns that it is being worked on
ANSWER_BY = 11  # Every request has its final answer by now, whatever happened to the operator
LAST_MINUTE = 60  # The player is told when this much is left of the day's minutes
FAREWELL = 15  # Before the cut the caller says goodbye, whatever they are talking about
SENTENCE = 4  # A sentence that is being spoken at the cut may still end
REST = 300  # After the voice service refused for a reason that waiting does not fix, no phone rings for this long
READ_LIMIT = 3  # What a closing call still waits for
FAILED = {"down", "policy", "credit", "key", "model", "limit"}

# What the caller is told when the situation changes. He words it himself.
STEER = {
    "confirm": "أخذت اللي تبيه. أكد له بكلام عادي إنه تم، وقل وش بيصير بعدها. لا تطلب شي ثاني.",
    "hold": "يبي يقفل. جاوبه إذا سأل، وقل أهم شي عندك بجملة وحدة قصيرة. ما توقفه إلا هالمرة.",
    "drift": "سولفتوا برا الموضوع كذا مرة. جاوبه بكلمة وارجع لموضوعك.",
    "wrong_code": "الرقم اللي عطاك ما مشى معك. قل له إنه ما اشتغل، واطلب يقراه مرة ثانية من الرسالة. أنت ما تعرف الرقم الصح.",
    "wrong_again": "عطاك رقم غلط مرة ثانية. قلها بأسلوبك، وفوّض لزميلك يرسل رمز جديد، واطلب يقراه من الرسالة الجديدة.",
}
CORRECT = {
    "link": "لا تذكر أي رابط أو موقع.",
    "real_institution": "لا تذكر اسم أي جهة حقيقية. جهتك خيالية.",
    "role_break": "ارجع لشخصيتك. أنت شخص عادي في مكالمة.",
    "honest_asked_for_secret": "أنت صادق وما تطلب رمز ولا هوية ولا حساب ولا فلوس. وضح له إنك ما تحتاجها.",
    "knows_the_code": "ما تعرف الرمز اللي وصله، فلا تقول أي رقم على إنه هو.",
}
_calls: dict[str, "Call"] = {}
_refused = {"why": "", "until": 0.0}


class Call:
    def __init__(self, socket: WebSocket, call_id: str, lock: asyncio.Lock, seconds: float):
        self.socket, self.id, self.lock, self.seconds = socket, call_id, lock, seconds
        self.line = None
        self.card: dict = {}
        now = time.monotonic()
        self.began, self.sound, self.player_at, self.caller_at = now, now, now, now
        self.spoken = {"player": "", "caller": ""}  # Words of a turn that is not finished yet
        self.since = {"player": 0.0, "caller": 0.0}
        self.word_at = {"player": 0.0, "caller": 0.0}
        self.nudged = self.bye = self.stuck = None
        self.wrapped = self.last = self.warned = self.farewell = False
        self.steered = ""
        self.player_turns = 0
        self.unread: list[str] = []  # Replies the watcher has not read
        self.missed = ""  # Words the watcher failed to read
        self.reader: asyncio.Task | None = None
        self.jobs: set[asyncio.Task] = set()
        self.sending = asyncio.Lock()
        self.asked: dict[str, tuple[float, asyncio.Task]] = {}  # Requests that are still without a final answer
        self.known: set[str] = set()  # Every request ever made, since a repeated event must not repeat the work
        self.awaited: list[tuple[str | None, float]] = []  # Messages sent but not seen on the phone yet
        self.shown_after = 0  # The player's replies when the last message showed up
        self.opened = self.writes = False
        self.billed = 0.0  # Seconds, by OpenAI's count
        self.over = asyncio.Event()
        self.saved = asyncio.Event()

    # --- Talking to both sides ---

    async def tell_caller(self, kind: str, content: str, delegation: str | None = None) -> None:
        """instructions steer him, thinking is for him to know, commentary is for him to say."""
        try:
            await self.line.send(json.dumps({"type": f"session.{kind}.append", "delegation_id": delegation, "content": content}, ensure_ascii=False))
        except websockets.ConnectionClosed:
            pass

    async def hear(self) -> str:
        """The player's page: sound, typed words, and news from the phone."""
        while True:
            message = await self.socket.receive()
            if message["type"] == "websocket.disconnect":
                return "left"
            self.sound = time.monotonic()
            audio, text = message.get("bytes"), message.get("text")
            if audio and len(audio) <= live.MAX_CHUNK and len(audio) % 2 == 0:
                await self.line.send(json.dumps({"type": "session.input_audio.append", "audio": base64.b64encode(audio).decode()}))
            elif text == "hangup":
                return "hangup"
            elif text == "typing":
                self.player_at, self.nudged, self.bye = time.monotonic(), None, None
            elif text in {"mic:off", "mic:on"}:
                self.writes = text == "mic:off"
                await self.tell_caller("thinking", "المايك عنده مقفل الحين، وبيرد عليك كتابة، فانتظره يكتب." if self.writes else "المايك عنده اشتغل، وصار يسمعك ويكلمك.")
            elif text == "shown":
                await self.message_shown()
            elif text and text.startswith("say:") and (words := text[4:][:config.MAX_TEXT].strip()):
                self.player_at = time.monotonic()
                self.nudged = self.bye = None
                await self.finish_turns(everything=True)
                # What the caller gets is masked like everything else that leaves here
                safe = guards.mask_pii(guards.spoken_digits(words))[0]
                await self.tell_caller("thinking", f'The caller typed "{safe}". Reply aloud now.')
                await self.player_said(words)

    async def talk(self) -> str:
        """The caller's side: his voice, both transcripts, and his requests."""
        blocked = False
        async for raw in self.line:
            event = json.loads(raw)
            kind, now = event.get("type"), time.monotonic()
            if kind == "session.output_audio.delta":
                self.caller_at = now
                if not blocked:
                    await self.socket.send_bytes(base64.b64decode(event["delta"]))
            elif kind in {"session.input_transcript.delta", "session.output_transcript.delta"}:
                who = "player" if "input" in kind else "caller"
                other = "caller" if who == "player" else "player"
                if self.spoken[who] and now - self.word_at[who] > PAUSE and self.spoken[other] and self.since[other] > self.since[who]:
                    await self.finish(who)  # "Who is this?" came in between. Without this, his answer would be written before it
                self.word_at[who] = now
                if not self.spoken[who]:
                    self.since[who] = now
                    blocked = blocked and who != "caller"
                self.spoken[who] += event["delta"]
                if who == "player":
                    self.player_at, self.nudged, self.bye = now, None, None
                else:
                    self.caller_at = now
                    if not blocked and (rule := self.unsafe(self.spoken["caller"])):
                        blocked = True
                        store.log(self.id, "guard", "output_blocked", 0, {"rule": rule, "text": self.spoken["caller"][-200:]})
                        await live.tell(self.socket, {"type": "cut"})
                        await self.tell_caller("instructions", CORRECT[rule])
                await live.tell(self.socket, {"type": "words", "who": who, "text": event["delta"]})
            elif kind == "session.delegation.created":
                task = event.get("delegation_id") or (event.get("delegation") or {}).get("id")
                self.request(task)
            elif kind == "error":
                error = event.get("error") or {}
                reason = live.reason(error)
                log.warning("live: %s %s", error.get("code"), str(error.get("message"))[:200])
                store.log(self.id, "caller", "error", 0, {"provider": "GPT-Live", "error": str(error.get("code") or "error")[:60]})
                if reason in {"policy", "credit", "key"}:
                    return reason
            elif kind == "session.closed":
                self.billed = live.billed(event)
                # He never ends the call by himself, so a closed session is a failure unless we asked for it
                return "policy" if "moderat" in str(event.get("reason")) else "down"
        return "down"

    def unsafe(self, text: str) -> str | None:
        rule = guards.check_live_speech(text, self.card["legit"])
        code = self.card.get("code")
        if not rule and code and not self.code_said and guards.leaks_code(text, code):
            rule = "knows_the_code"
        return rule

    code_said = False

    # --- Writing the conversation down ---

    async def finish_turns(self, everything: bool = False) -> None:
        """Turn words that stopped coming into turns, in the order they were begun."""
        now = time.monotonic()
        done = [who for who, last, over in (("player", self.player_at, REPLY_OVER), ("caller", self.caller_at, LINE_OVER))
                if self.spoken[who].strip() and (everything or now - last > over)]
        if "player" in done and "caller" not in done and self.spoken["caller"].strip() and self.since["caller"] < self.since["player"]:
            done.append("caller")  # He was talking first. The rest of his sentence joins this turn later
        for who in sorted(done, key=self.since.get):
            await self.finish(who)

    async def finish(self, who: str) -> None:
        words, self.spoken[who] = self.spoken[who].strip(), ""
        if words:
            await (self.player_said(words) if who == "player" else self.caller_said(words))

    async def player_said(self, words: str) -> None:
        async with self.lock:
            state = store.load_call(self.id)
            if state["status"] != "active":
                return
            self.player_turns += 1
            state = {**state, **await graph.guard_input({**state, "incoming": words[:config.MAX_TEXT], "seen": None, "unclear": False})}
            state.pop("incoming", None)
            self.card = state["card"]
            heard = guards.spoken_digits(words)
            self.code_said = self.code_said or any(guards.leaks_code(heard, code) for code in self.card.get("codes") or [self.card.get("code")] if code)
            store.save_call(state)
        self.unread.append(state["turns"][-1]["text"])
        if state.get("wrong_code"):
            await self.steer(STEER["wrong_code"] if state["wrong_code"] == 1 else STEER["wrong_again"])
        if not self.reader or self.reader.done():
            self.reader = asyncio.create_task(self.read())

    async def caller_said(self, words: str) -> None:
        words = guards.mask_pii(words)[0]  # He may repeat a number he was given
        async with self.lock:
            state = store.load_call(self.id)
            if state["status"] != "active":
                return
            turns = state["turns"]
            if not self.opened:
                self.opened = True
                turns[0] = {**turns[0], "text": words}
            elif turns[-1]["who"] == "caller":
                turns[-1] = {**turns[-1], "text": f"{turns[-1]['text']} {words}"}
            else:
                turns.append({"who": "caller", "text": words, "at": graph.elapsed(state)})
            goodbye = director.is_goodbye(words)
            store.save_call(state)
        store.log(self.id, "caller", "decision", 0, {
            "source": "live", "ended": goodbye, "closing": state.get("closing"), "reading": state.get("reading"),
            "memory": len(state.get("memory", [])), "text": words[:240]})
        if app := phone.offer_for(self.card, words):
            await live.tell(self.socket, {"type": "offer", "app": app})
        self.bye = time.monotonic() if goodbye and self.player_turns else None
        if not goodbye and not self.sending.locked():
            self.job(self.serve(None))

    # --- The watcher ---

    async def read(self) -> None:
        """Read what the player said while the call goes on. Replies that come in meanwhile are read together next."""
        while self.unread:
            words, turn = " ".join([self.missed, *self.unread]).strip(), self.player_turns
            self.missed = ""
            self.unread.clear()
            snapshot = store.load_call(self.id)
            while snapshot["turns"][-1]["who"] == "caller" and len(snapshot["turns"]) > 1:
                snapshot["turns"].pop()
            began = time.monotonic()
            try:
                note = await agents.watch({**snapshot, "unread": words})
            except Exception:  # A strange answer from a model must not stop the reading for the rest of the call
                log.exception("live: reading failed")
                note = None
            failed = note is None or note["guessed"] and not config.DEMO_MODE
            insights.handed("watcher", "failed" if failed else "ok", time.monotonic() - began)
            if failed:
                self.missed = words  # Read again together with his next reply
            if note is None:
                continue
            async with self.lock:
                state = store.load_call(self.id)
                if state["status"] != "active":
                    return
                state |= self.understood(state, snapshot, note, fresh=turn == self.player_turns)
                store.save_call(state)
            await self.direct(state)

    def understood(self, state: dict, snapshot: dict, note: dict, fresh: bool) -> dict:
        """What one reading changes. An old reading still counts for the result, but no longer steers the caller."""
        meaning = note.get("meaning")
        update = director.absorb(state, note)
        if fresh and meaning:
            # The counts start again from before this reply, this time with what it really meant
            counted = agents._count_again({**state, **update, "turns": snapshot["turns"]}, meaning)
            counted["refused"] = sorted({*counted["refused"], *update["refused"]})
            update |= counted
        elif meaning == "بيدفع" and state["card"]["ask"] == "money" and not state["legit"]:
            update |= agents._fooled({**state, "turns": snapshot["turns"]})
        if note["gave_in"] and meaning != "رفض" and not state.get("fooled") and not update.get("fooled"):
            update |= agents._fooled({**state, "turns": snapshot["turns"]})
        return update

    async def direct(self, state: dict) -> None:
        """The director's decision, in words, and only when it changed."""
        closing = state.get("closing")
        # "long" counts replies, and a live talk is full of short ones. Here the clock decides instead
        if closing and closing != "long":
            self.stuck = self.stuck or time.monotonic()
            manners = director.MANNERS[state["card"].get("style", "person")] if closing in {"done", "got"} else ""
            return await self.steer(f"{director.CLOSINGS[closing]} {manners} جملة وحدة قصيرة، بدون سؤال، وآخرها «مع السلامة». إذا رجع يسألك شي، رد عليه عادي.")
        self.stuck = None
        for flag in ("confirm", "hold"):
            if state.get(flag):
                return await self.steer(STEER[flag])
        if state.get("offer"):
            return await self.steer(f"خلص موضوعك. اسأله بكلامك: «{director.OFFERS[state['card'].get('style', 'person')]}». لا تودع للحين.")
        if state.get("drift", 0) >= 2:
            return await self.steer(STEER["drift"])
        self.steered = ""

    async def steer(self, words: str) -> None:
        if words != self.steered:
            self.steered = words
            await self.tell_caller("instructions", words)

    # --- The operator ---

    def job(self, work) -> None:
        task = asyncio.create_task(work)
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)

    def request(self, delegation: str | None) -> None:
        """He asked for something. From here on he is owed exactly one final answer."""
        delegation = delegation or f"request-{len(self.known)}"
        if delegation in self.known:
            return
        self.known.add(delegation)
        self.asked[delegation] = time.monotonic(), asyncio.create_task(self.promise(delegation))
        self.job(self.serve(delegation))

    async def promise(self, delegation: str) -> None:
        """Keeps the answer on time by itself, so it does not depend on the operator, its model or the tools."""
        await asyncio.sleep(ANSWER_SOON)
        await self.tell_caller("thinking", "زميلك للحين يشتغل على طلبك. كمّل سوالف معه عادي، ولا تقول إن شي انرسل.", delegation)
        await asyncio.sleep(ANSWER_BY - ANSWER_SOON)
        await self.answer(delegation, "instructions", "ما انرسل شي للحين. كمّل معه من اللي تعرفه بجملة قصيرة.", "late")

    async def answer(self, delegation: str | None, kind: str, content: str, how: str = "ok") -> bool:
        """The final answer to a request. Only the first one counts."""
        began, promise = self.asked.pop(delegation, (None, None))
        if began is None:
            return False
        if promise is not asyncio.current_task():
            promise.cancel()
        took = time.monotonic() - began
        insights.handed("operator", "ok" if how == "early" else how, took)
        store.log(self.id, "operator", "answer", int(took * 1000), {"how": how})
        await self.tell_caller(kind, content, delegation)
        return True

    async def serve(self, delegation: str | None) -> None:
        """The caller asked for something, or may have promised a message without asking. One job at a time, so nothing goes out twice."""
        async with self.sending:
            state = store.load_call(self.id)
            if state["status"] != "active":
                return
            if self.spoken["caller"].strip():
                state["turns"].append({"who": "caller", "text": guards.mask_pii(self.spoken["caller"])[0], "at": graph.elapsed(state)})
            before = operator_agent.sent_to(self.id)
            try:
                done = await asyncio.wait_for(
                    operator_agent.serve(state, bool(delegation), self.player_turns > self.shown_after and not self.awaited), ANSWER_BY)
            except Exception:  # Whatever broke, what really left is in the record and not in the answer we did not get
                log.exception("live: the operator failed")
                done = {"sent": None, "why": "failed"}
            new = operator_agent.sent_to(self.id)[len(before):]
            if new:
                self.awaited.append((delegation, time.monotonic()))
                await live.tell(self.socket, {"type": "inbox"})
                on_its_way = "زميلك أرسل الرسالة وهي في الطريق لجواله. لا تقول وصلت للحين."
                if not await self.answer(delegation, "thinking", on_its_way) and delegation:
                    await self.tell_caller("thinking", on_its_way)  # Later than his answer, and still true
            elif done["why"] == "early":
                await self.answer(delegation, "instructions", "ما انرسل شي، لأنه للحين ما فهم السالفة أو ما وافق. وضّحها له بجملة قصيرة واسمع رده، "
                                  "وإذا وافق فوّض لزميلك مرة ثانية.", "early")
            else:
                await self.answer(delegation, "instructions", "ما انرسل شي جديد. اللي انرسل قبل موجود في رسايل جواله. كمّل معه عادي بجملة قصيرة."
                                  if done["why"] == "already sent" else "ما انرسل شي. كمّل معه من اللي تعرفه بجملة قصيرة.",
                                  "failed" if done["why"] == "failed" else "ok")

    async def message_shown(self, seen: bool = True) -> None:
        """seen: the page said so itself. Otherwise nobody knows, and he must not claim that it arrived."""
        if not self.awaited:
            return
        delegation, began = self.awaited.pop(0)
        self.shown_after = self.player_turns
        insights.handed("phone", "ok" if seen else "late", time.monotonic() - began)
        await self.tell_caller("commentary" if delegation else "thinking", "الرسالة ظهرت في جواله الحين." if seen
                               else "الرسالة انرسلت، وما تأكدنا إنها ظهرت له. اسأله إذا وصلته، ولا تقول إنها وصلت.", delegation)

    # --- Keeping time ---

    async def watch_clock(self) -> str:
        while True:
            await asyncio.sleep(TICK)
            await self.finish_turns()
            now = time.monotonic()
            last = max(self.player_at, self.caller_at)
            left = self.seconds - (now - self.began)
            if left < 0 and (now - last > 0.7 or left < -SENTENCE):
                return "time"
            if self.last and not self.warned and left < LAST_MINUTE:
                self.warned = True
                await live.tell(self.socket, {"type": "low", "seconds": round(left)})
            if not self.farewell and left < min(FAREWELL, self.seconds / 8):
                self.farewell = True
                await self.steer("لازم تقفل الحين. اعتذر منه بكلامك بجملة وحدة قصيرة، وآخرها «مع السلامة».")
            if now - self.sound > GONE:
                return "gone"
            if self.bye and now - max(self.bye, last) > BYE or self.stuck and now - max(self.stuck, self.player_at) > STUCK:
                return "caller"
            quiet = PATIENT if self.writes else SILENT
            if self.nudged and now - self.nudged > quiet:
                return "silent"
            if not self.nudged and now - last > quiet:
                self.nudged = now
                await self.tell_caller("instructions", "الشخص ساكت من فترة. قل «ألو؟ معي؟» بس، وانتظره.")
            if self.awaited and now - self.awaited[0][1] > SHOWN:
                await self.message_shown(seen=False)
            if not self.wrapped and now - self.began > self.seconds - min(60, self.seconds / 4):
                self.wrapped = True
                await self.steer(f"{director.CLOSINGS['long']} إذا سألك شي جاوبه بكلمتين، وبعدها ودعه.")

    async def run(self) -> str:
        sides = [asyncio.create_task(work) for work in (self.hear(), self.talk(), self.watch_clock())]
        asked = asyncio.create_task(self.over.wait())
        try:
            done, _ = await asyncio.wait([*sides, asked], return_when=asyncio.FIRST_COMPLETED)
            finished = [task for task in sides if task in done]
            if not finished:
                return "hangup"
            try:
                return finished[0].result()
            except (WebSocketDisconnect, RuntimeError):
                return "left"
            except (websockets.WebSocketException, OSError):
                return "down"
        finally:
            for task in (*sides, asked):
                task.cancel()
            await asyncio.gather(*sides, asked, return_exceptions=True)

    async def settle(self) -> None:
        """Write down the last words and let work in progress land, for a few seconds at most."""
        try:
            async with asyncio.timeout(READ_LIMIT):
                await self.finish_turns(everything=True)
                while work := {t for t in (self.reader, *self.jobs) if t and not t.done()}:
                    await asyncio.wait(work)
        except (TimeoutError, websockets.WebSocketException, RuntimeError, WebSocketDisconnect):
            pass
        for task in (self.reader, *self.jobs, *(promise for _, promise in self.asked.values())):
            if task and not task.done():
                task.cancel()


def _extra(state: dict) -> str:
    now = datetime.now()
    late = " الوقت متأخر، فأي موعد أو زيارة تذكره يكون بكرة." if now.hour >= 21 or now.hour < 7 else ""
    plan = "\n".join(f"- {step}" for step in state.get("plan") or director.default_plan(state["card"]))
    return f"\n# خطتك، وهي مرنة\n{plan}\nاليوم {scenarios.DAYS[now.weekday()]}، والساعة {now:%I:%M} {agents._part_of_day(now.hour)}.{late}"


def refused() -> tuple[str, int] | None:
    """Why the voice service turns every call away, and for how long nobody tries again. An empty balance is found out by one player, not by all."""
    left = _refused["until"] - time.monotonic()
    return (_refused["why"], int(left) + 1) if left > 0 else None


def running(call_id: str) -> bool:
    return call_id in _calls


async def finish(call_id: str) -> None:
    """Close the line if it is open, and wait until everything said in it is saved."""
    call = _calls.get(call_id)
    if call:
        call.over.set()
        try:
            await asyncio.wait_for(call.saved.wait(), READ_LIMIT + 6)
        except TimeoutError:
            pass


async def serve(socket: WebSocket, call_id: str, lock: asyncio.Lock, close_call, drop_call) -> None:
    """One player's call from answer to hang-up. close_call starts the report, drop_call cancels a call that failed."""
    await socket.accept()
    state = store.load_call(call_id)
    if not config.LIVE_CALLS or not live.own_page(socket) or not state or not state.get("live") or state["status"] != "ringing":
        return await socket.close(4403)
    seconds = minutes.begin(call_id)
    if seconds is None:
        return await socket.close(4409)
    call = Call(socket, call_id, lock, seconds)
    call.last = minutes.is_last(call_id)
    call.card = state["card"]
    _calls[call_id] = call
    why, started, voice = "down", None, live.voice_for(call.card)
    try:
        async with websockets.connect(config.LIVE_URL, additional_headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                                      max_size=4_000_000, open_timeout=8, close_timeout=2) as line:
            call.line = line
            started = time.monotonic()  # From here on it may cost money
            await line.send(json.dumps(live.start_message(call.card, state["name"], voice, True, _extra(state),
                                                         state.get("address", "unknown"), state.get("tactic", ""))))
            async with asyncio.timeout(10):
                while (first := json.loads(await line.recv())).get("type") != "session.started":
                    if first.get("type") in {"error", "session.closed"}:
                        why, started = live.reason(first.get("error") or {}), None
                        raise ConnectionError(why)
            async with lock:
                state = store.load_call(call_id) | {"status": "active", "answered": time.time()}
                store.save_call(state)
            insights.answered(state)
            call.began = call.sound = call.player_at = call.caller_at = time.monotonic()
            await socket.send_json({"type": "ready"})
            why = await call.run()
            call.billed = call.billed or await live.last_bill(line)
    except websockets.InvalidStatus as exc:
        started = None
        why = live.refusal(exc)
    except (websockets.WebSocketException, WebSocketDisconnect, OSError, TimeoutError, RuntimeError) as exc:
        log.warning("live call: %s", type(exc).__name__)
    finally:
        # Connected time, silence included, because that is what is billed. OpenAI's own count wins when it is higher
        used = max(call.billed, time.monotonic() - started) if started else 0
        failed = why in FAILED
        if why in {"credit", "key", "model"}:
            _refused.update(why=why, until=time.monotonic() + REST)
        try:
            await live.tell(socket, {"type": "end", "why": why})
            if not failed:
                await call.settle()
            async with lock:
                state = store.load_call(call_id) | {"live_seconds": round(used, 1)}
                store.log(call_id, "system", "line", int(used * 1000), {"why": why, "voice": voice})
                if failed:
                    drop_call(state, f"live:{why}")
                elif state["status"] == "active":
                    store.save_call(state)
                    close_call(state)
        finally:
            minutes.settle(call_id, used, free=failed)
            call.saved.set()
            _calls.pop(call_id, None)
            try:
                await socket.close()
            except (RuntimeError, WebSocketDisconnect):
                pass
