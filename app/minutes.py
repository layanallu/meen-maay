"""Who may use a live call, and for how long. Every second costs money, so each call holds its minutes before it starts.

Seconds already used are in the database and survive a restart. Calls in progress and the queue live in memory,
which is enough because the server runs as one process.
"""

import hashlib
import secrets
import time
from dataclasses import dataclass

from . import config, store

LEAST = 60  # Seconds. With less than this left there is no time for a story
HOLD = 45  # Seconds a line waits for the player to answer
GONE = 12  # Seconds without a sign before someone loses their place in the queue


class Full(RuntimeError):
    """No minutes left. The message says whose: total, day, player or network."""


@dataclass
class Seat:
    player: str
    network: str
    seconds: float
    until: float
    active: bool = False


_seats: dict[str, Seat] = {}
_queue: dict[str, float] = {}  # call: when it last asked. The order of arrival is the order of the queue
_salt = {"day": "", "value": ""}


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


def allowance(player: str, net: str) -> float:
    """Seconds the next call may last. Raises Full when that is too short for a call."""
    _tidy()
    day = today()
    left = {
        "total": config.LIVE_MINUTES_TOTAL * 60 - _used() - _held(),
        "day": day_limit() * 60 - _used("day=?", day) - _held(),
        "player": config.LIVE_MINUTES_PLAYER * 60 - _used("day=? AND player=? AND NOT free", day, player) - _held(player=player),
        "network": config.LIVE_MINUTES_NETWORK * 60 - _used("day=? AND network=? AND NOT free", day, net) - _held(network=net),
    }
    for whose, seconds in left.items():
        if seconds < min(LEAST, config.LIVE_SECONDS):
            raise Full(whose)
    return min(config.LIVE_SECONDS, *left.values())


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
    try:
        seconds = allowance(player, net)
    except Full:
        _queue.pop(call_id, None)
        raise
    place = list(_queue).index(call_id) + 1
    if place > config.LIVE_LINES - len(_seats):
        return place
    del _queue[call_id]
    _seats[call_id] = Seat(player, net, seconds, time.monotonic() + HOLD)
    return 0


def begin(call_id: str) -> float | None:
    """The player answered. Returns the longest this call may last, or None without a held line."""
    _tidy()
    seat = _seats.get(call_id)
    if not seat or seat.active:
        return None
    seat.active = True
    with store._db() as db:
        # Written in full at once. If the server stops in the middle, the bill is guessed too high, never too low.
        db.execute("INSERT INTO live_use VALUES (?,?,?,?,?,0) ON CONFLICT(call_id) DO UPDATE SET seconds=seconds+excluded.seconds",
                   (call_id, today(), seat.player, seat.network, seat.seconds))
    return seat.seconds


def settle(call_id: str, seconds: float, free: bool = False) -> None:
    """The line closed. Seconds not used go back, and a call that failed does not count against the player."""
    seat = _seats.pop(call_id, None)
    if seat and seat.active:
        with store._db() as db:
            db.execute("UPDATE live_use SET seconds=MAX(0, seconds-?), free=? WHERE call_id=?", (seat.seconds - seconds, int(free), call_id))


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
