"""Numbers for the host: who came, who played and what fooled them.

Counted as things happen, by day, without names, words or ids. So they stay after the calls themselves are deleted.
"""

import re
import time
from collections import defaultdict

from . import config, live, minutes, scenarios, store

_SLOT_RE = re.compile(r"\{([a-z]+)\d?\}")
SLOTS = {"day": "يوم", "listing": "الإعلان", "item": "الشحنة"}  # Details that change with each call
RIGHT = {"caught", "trusted_right"}


def add(name: str, count: float = 1) -> None:
    store.tally({name: count})


def _at_hour(name: str, count: float = 1) -> None:
    """The same count for its day and for its hour, so the host sees when people come."""
    add(name, count)
    add(f"hour:{time.strftime('%H')}:{name}", count)


def handed(to: str, how: str, seconds: float) -> None:
    """One hand-off between the parts of a live call: to the operator, the watcher or the phone. how: ok, late or failed."""
    add(f"link:{to}:{how}")
    add(f"link:{to}:seconds", round(seconds, 2))


def visit(player: str) -> None:
    """Counts a browser once, not each time it opens the page. Two browsers of one person count as two."""
    with store._db() as db:
        new = not db.execute("SELECT 1 FROM visitors WHERE player=?", (player,)).fetchone()
        db.execute("INSERT INTO visitors VALUES (?,0,?) ON CONFLICT(player) DO UPDATE SET seen=excluded.seen", (player, time.time()))
    _at_hour("opens")
    if new:
        add("visitors")


_turned: dict[str, set] = {}


def turned_away(player: str, whose: str, host: bool) -> None:
    """Someone wanted another call and there were no minutes. Once a day each, so the host sees how much more is wanted."""
    day = minutes.today()
    if host or player in _turned.setdefault(day, set()):
        return
    for old in [d for d in _turned if d != day]:
        del _turned[old]
    _turned[day].add(player)
    add("turned")
    add(f"turned:{whose}")


def answered(state: dict) -> None:
    if state.get("host"):
        return
    with store._db() as db:
        first = db.execute("""INSERT INTO visitors VALUES (?,1,?) ON CONFLICT(player) DO UPDATE SET tried=1, seen=excluded.seen
                              WHERE NOT tried""", (state["player"], time.time())).rowcount
    _at_hour("calls")
    if first:
        add("tried")


def judged(state: dict) -> None:
    if state.get("host"):
        return
    outcome = state["outcome"]
    add("done")
    _at_hour("right" if outcome in RIGHT else "wrong")
    add(f"outcome:{outcome}")
    _at_hour("seconds", state.get("live_seconds") or max(t["at"] for t in state["turns"]))
    add(f"story:{state['scenario']}:{'right' if outcome in RIGHT else 'wrong'}")
    if outcome == "fooled":
        add(f"story:{state['scenario']}:fooled")


def rated(state: dict, value: str, before: str | None) -> None:
    """A second tap changes the answer instead of adding one."""
    if state.get("host") or value == before:
        return
    add(f"rating:{value}")
    if before:
        add(f"rating:{before}", -1)


def summary() -> dict:
    """Counts per day. The page adds up whichever days the host picks."""
    with store._db() as db:
        rows = db.execute("SELECT day, name, count FROM tally ORDER BY day").fetchall()
    days = defaultdict(dict)
    for row in rows:
        days[row["day"]][row["name"]] = row["count"]
    used = minutes.by_day()
    cards, topics = scenarios.load_all(), scenarios.topics()
    use = minutes.summary()
    return {"today": minutes.today(),
            "days": [{"day": day, "counts": days.get(day, {}), "used": round(used.get(day, 0), 1), "limit": minutes.day_limit(day)}
                     for day in sorted({*days, *used})],
            "stories": {card["id"]: {"org": card["org"], "goal": _SLOT_RE.sub(lambda m: SLOTS.get(m[1], "…"), card["goal"]), "legit": card["legit"], "topic": topics[card["topic"]]["label"]}
                        for card in cards.values()},
            "live": use | {"on": config.LIVE_CALLS, "price": live.PER_MINUTE, "spent": round(use["used"] * live.PER_MINUTE, 2),
                            "budget": config.BUDGET_USD, "allSpent": round(minutes.spent(), 4), "player": config.LIVE_MINUTES_PLAYER,
                            "normalDay": config.LIVE_MINUTES_DAY, "bigDay": config.LIVE_BIG_DAY, "bigMinutes": config.LIVE_MINUTES_BIG_DAY}}
