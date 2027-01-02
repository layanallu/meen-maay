"""Who may use a live call, and for how long. Every second costs money, so each call holds its minutes before it starts.

Seconds already used are in the database and survive a restart. Calls in progress and the queue live in memory,
which is enough because the server runs as one process.
"""

import hashlib
import heapq
import json
import math
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass

from . import config, metrics, store

PER_MINUTE = 0.05  # US dollars, by OpenAI's price list on 1 January 2027. Silence and waiting cost the same as talking
FOR_TEXT = 0.05  # Dollars the voice leaves for the agents behind the last calls
LEAST = 60  # Seconds. With less than this left there is no time for a story
HOLD = 45  # Seconds a line waits for the player to answer
GONE = 12  # Seconds without a sign before someone loses their place in the queue


RING = 15  # Seconds a phone usually rings before the player answers
USUAL = 180  # Seconds in a call, until enough calls have shown it


class Full(RuntimeError):
    """No minutes left. The message says whose: total, day, player or network."""


class Busy(RuntimeError):
    """The last minutes are promised to calls that may not need them all, so waiting can still help."""


@dataclass
class Seat:
    player: str
    network: str
    seconds: float
    until: float
    began: float = 0
    active: bool = False


_seats: dict[str, Seat] = {}
_queue: dict[str, float] = {}  # call: when it last asked. The order of arrival is the order of the queue
_salt = {"day": "", "value": ""}


# What the host can change while the server runs. A saved value wins over the environment
CHANGEABLE = {"BUDGET_USD": float, "LIVE_MINUTES_TOTAL": float, "LIVE_MINUTES_DAY": float, "LIVE_MINUTES_PLAYER": float,
              "LIVE_BIG_DAY": str, "LIVE_MINUTES_BIG_DAY": float}


def load_limits() -> None:
    for name, value in store.settings().items():
        if name in CHANGEABLE:
            setattr(config, name, CHANGEABLE[name](value))


def change_limits(budget: float, day: float, player: float, big_day: str, big_minutes: float) -> None:
    """The total follows the budget, with a tenth and at most $2 kept for the text models and tests."""
    values = {"BUDGET_USD": budget, "LIVE_MINUTES_TOTAL": round((budget - min(2, budget / 10)) / PER_MINUTE), "LIVE_MINUTES_DAY": day,
              "LIVE_MINUTES_PLAYER": player, "LIVE_BIG_DAY": big_day, "LIVE_MINUTES_BIG_DAY": big_minutes}
    store.save_settings(values)
    load_limits()


def today() -> str:
    return time.strftime("%Y-%m-%d")


def network(address: str) -> str:
    """An address turned into a code that means nothing after today, since the salt is never saved."""
    if _salt["day"] != today():
        _salt.update(day=today(), value=secrets.token_hex(16))
    return hashlib.sha256(f"{_salt['value']}{address}".encode()).hexdigest()[:16]


def day_limit(day: str = "") -> float:
    return config.LIVE_MINUTES_BIG_DAY if (day or today()) == config.LIVE_BIG_DAY else config.LIVE_MINUTES_DAY


def _used(where: str = "1", *values) -> float:
    with store._db() as db:
        return db.execute(f"SELECT COALESCE(SUM(seconds), 0) FROM live_use WHERE {where}", values).fetchone()[0]


def _held(**match) -> float:
    """Seconds promised to lines that have not started. Started ones are in the database already."""
    return sum(s.seconds for s in _seats.values() if not s.active and all(getattr(s, k) == v for k, v in match.items()))


def _returning() -> float:
    """The most that calls in progress can still give back."""
    now = time.monotonic()
    return sum(s.seconds - (now - s.began if s.active else 0) for s in _seats.values())


def _left(player: str, net: str) -> dict[str, float]:
    """Seconds nobody has spent or been promised, for each limit."""
    day, total = today(), config.LIVE_MINUTES_TOTAL * 60
    if config.BUDGET_USD:
        total = min(total, (config.BUDGET_USD - FOR_TEXT - metrics.text_cost()) / PER_MINUTE * 60)
    return {
        "total": total - _used() - _held(),
        "day": day_limit() * 60 - _used("day=?", day) - _held(),
        "player": config.LIVE_MINUTES_PLAYER * 60 - _used("day=? AND player=? AND NOT free", day, player) - _held(player=player),
        "network": config.LIVE_MINUTES_NETWORK * 60 - _used("day=? AND network=? AND NOT free", day, net) - _held(network=net),
    }


def allowance(player: str, net: str) -> float:
    """Seconds the next call may last. Raises Full when that is too short for a call, or Busy when it may still change."""
    _tidy()
    left = _left(player, net)
    for whose, seconds in left.items():
        if seconds < min(LEAST, config.LIVE_SECONDS):
            if whose in {"total", "day"} and seconds + _returning() >= LEAST:
                raise Busy(whose)
            raise Full(whose)
    return min(config.LIVE_SECONDS, *left.values())


def spent() -> float:
    """Dollars since the beginning, for the voice and the text models. Calls in progress count for what they have lasted."""
    now = time.monotonic()
    ahead = sum(max(0, s.seconds - (now - s.began)) for s in _seats.values() if s.active)
    return (_used() - ahead) / 60 * PER_MINUTE + metrics.text_cost()


def over_budget() -> bool:
    return config.BUDGET_USD > 0 and spent() >= config.BUDGET_USD


def _book(call_id: str, player: str | None, net: str | None, seconds: float) -> None:
    """Written in full at once. If the server stops in the middle, the bill is guessed too high, never too low."""
    with store._db() as db:
        db.execute("INSERT INTO live_use VALUES (?,?,?,?,?,0) ON CONFLICT(call_id) DO UPDATE SET seconds=seconds+excluded.seconds",
                   (call_id, today(), player, net, seconds))


def _correct(call_id: str, booked: float, seconds: float, free: bool) -> None:
    with store._db() as db:
        db.execute("UPDATE live_use SET seconds=MAX(0, seconds-?), free=? WHERE call_id=?", (booked - seconds, int(free), call_id))


@contextmanager
def trial(call_id: str):
    """The trial page spends the same money. Yields the longest it may last, and takes what it really lasted in "used"."""
    bill = {"seconds": min(config.LIVE_SECONDS, _left("", "")["total"]), "used": 0.0}
    if bill["seconds"] < min(LEAST, config.LIVE_SECONDS):
        raise Full("total")
    _book(call_id, None, None, bill["seconds"])
    try:
        yield bill
    finally:
        _correct(call_id, bill["seconds"], bill["used"], True)


def is_last(call_id: str) -> bool:
    """Whether the minutes end with this call, so that its player can be told before it closes."""
    seat = _seats[call_id]
    return seat.seconds < config.LIVE_SECONDS or _left(seat.player, seat.network)["player"] < LEAST


def _tidy() -> None:
    now = time.monotonic()
    for call_id in [k for k, s in _seats.items() if not s.active and s.until < now]:
        del _seats[call_id]
    for call_id in [k for k, seen in _queue.items() if now - seen > GONE]:
        del _queue[call_id]


def ask(call_id: str, player: str, net: str) -> int:
    """Ask for a line. 0 means it is held for this call, anything else is the place in the queue."""
    _tidy()
    if call_id in _seats:
        return 0
    _queue[call_id] = time.monotonic()
    place, seconds = list(_queue).index(call_id) + 1, 0.0
    try:
        seconds = allowance(player, net)
    except Busy:
        pass
    except Full:
        _queue.pop(call_id, None)
        raise
    if not seconds or place > config.LIVE_LINES - len(_seats):
        return place
    del _queue[call_id]
    _seats[call_id] = Seat(player, net, seconds, time.monotonic() + HOLD)
    return 0


def wait(place: int) -> int:
    """About how many minutes until this place in the queue gets a line. An estimate, since nobody knows when a call ends."""
    with store._db() as db:
        row = db.execute("""SELECT COUNT(*) AS calls, AVG(seconds) AS seconds FROM (SELECT seconds FROM live_use WHERE NOT free AND seconds > 0
                            AND call_id NOT IN (SELECT value FROM json_each(?)) ORDER BY rowid DESC LIMIT 30)""",
                         (json.dumps([call_id for call_id, seat in _seats.items() if seat.active]),)).fetchone()
    usual = row["seconds"] if row["calls"] >= 5 else USUAL
    now = time.monotonic()
    # When each line comes free. A call that already went past the usual may end any moment
    free = [max(20.0, min(usual, s.seconds) - (now - s.began)) if s.active else usual + RING for s in _seats.values()]
    spare = config.LIVE_LINES - len(free)
    if place > spare or not free:  # Otherwise a line is free, and he waits for the minutes of a call in progress
        free += [0.0] * spare
    heapq.heapify(free)
    moment = 0.0
    for _ in range(place):
        moment = heapq.heappop(free)
        heapq.heappush(free, moment + RING + usual)
    return max(1, math.ceil(moment / 60))


def of_player(player: str) -> dict:
    """What one player used of today's minutes. A call in progress counts for what it has lasted so far."""
    now = time.monotonic()
    ahead = sum(max(0, s.seconds - (now - s.began)) for s in _seats.values() if s.active and s.player == player)
    used = _used("day=? AND player=? AND NOT free", today(), player) - ahead
    return {"used": round(max(0, used) / 60, 1), "of": config.LIVE_MINUTES_PLAYER}


def begin(call_id: str) -> float | None:
    """The player answered. Returns the longest this call may last, or None without a held line."""
    _tidy()
    seat = _seats.get(call_id)
    if not seat or seat.active:
        return None
    seat.active, seat.began = True, time.monotonic()
    _book(call_id, seat.player, seat.network, seat.seconds)
    return seat.seconds


def settle(call_id: str, seconds: float, free: bool = False) -> None:
    """The line closed. Seconds not used go back, and a call that failed does not count against the player."""
    seat = _seats.pop(call_id, None)
    if seat and seat.active:
        _correct(call_id, seat.seconds, seconds, free)


def release(call_id: str) -> None:
    """Nobody answered, so the next one in the queue gets the line."""
    _queue.pop(call_id, None)
    if call_id in _seats and not _seats[call_id].active:
        del _seats[call_id]


def by_day() -> dict[str, float]:
    """Minutes that were paid for, tests and failed calls included."""
    with store._db() as db:
        return {row["day"]: row["seconds"] / 60 for row in db.execute("SELECT day, SUM(seconds) AS seconds FROM live_use GROUP BY day")}


def summary() -> dict:
    """For the host's page."""
    _tidy()
    return {"used": _used() / 60, "total": config.LIVE_MINUTES_TOTAL, "usedToday": _used("day=?", today()) / 60, "day": day_limit(),
            "talking": sum(s.active for s in _seats.values()), "waiting": len(_queue), "lines": config.LIVE_LINES}
