"""Numbers for the host: who came, who played and what fooled them.

Counted as things happen, by day, without names, words or ids. So they stay after the calls themselves are deleted.
"""

import time
from collections import defaultdict

from . import config, live, minutes, scenarios, store

RIGHT = {"caught", "trusted_right"}


def add(name: str, count: float = 1) -> None:
    with store._db() as db:
        db.execute("INSERT INTO tally VALUES (?,?,?) ON CONFLICT(day, name) DO UPDATE SET count=count+excluded.count",
                   (minutes.today(), name, count))


def visit(player: str) -> None:
    """Counts a browser once, not each time it opens the page. Two browsers of one person count as two."""
    with store._db() as db:
        new = not db.execute("SELECT 1 FROM visitors WHERE player=?", (player,)).fetchone()
        db.execute("INSERT INTO visitors VALUES (?,0,?) ON CONFLICT(player) DO UPDATE SET seen=excluded.seen", (player, time.time()))
    add("opens")
    if new:
        add("visitors")


def answered(state: dict) -> None:
    if state.get("host"):
        return
    with store._db() as db:
        first = db.execute("""INSERT INTO visitors VALUES (?,1,?) ON CONFLICT(player) DO UPDATE SET tried=1, seen=excluded.seen
                              WHERE NOT tried""", (state["player"], time.time())).rowcount
    add("calls")
    if first:
        add("tried")


def judged(state: dict) -> None:
    if state.get("host"):
        return
    outcome = state["outcome"]
    add("done")
    add("right" if outcome in RIGHT else "wrong")
    add(f"outcome:{outcome}")
    add("seconds", state.get("live_seconds") or max(t["at"] for t in state["turns"]))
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
    with store._db() as db:
        rows = db.execute("SELECT day, name, count FROM tally ORDER BY day").fetchall()
    total, days, stories = defaultdict(float), defaultdict(lambda: defaultdict(float)), defaultdict(lambda: defaultdict(float))
    for row in rows:
        total[row["name"]] += row["count"]
        if row["name"].startswith("story:"):
            _, story, what = row["name"].split(":")
            stories[story][what] += row["count"]
        else:
            days[row["day"]][row["name"]] += row["count"]
    cards, topics = scenarios.load_all(), scenarios.topics()
    table = []
    for story, seen in stories.items():
        card, played = cards.get(story), seen["right"] + seen["wrong"]
        if card:
            table.append({"id": story, "topic": topics[card["topic"]]["label"], "caller": card["org"], "legit": card["legit"],
                          "goal": card["goal"], "played": played, "wrong": seen["wrong"], "fooled": seen["fooled"]})
    # One player who fell for a story proves little, so stories played more come first among equals
    table.sort(key=lambda s: (-(s["wrong"] / (s["played"] + 2)), -s["played"]))
    pick = ("visitors", "tried", "opens", "calls", "done", "right", "wrong", "seconds")
    use = minutes.summary()
    return {"total": {k: total[k] for k in pick}, "outcomes": {k: total[f"outcome:{k}"] for k in ("caught", "trusted_right", "fooled", "lucky", "wronged")},
            "ratings": {k: total[f"rating:{k}"] for k in ("real", "almost", "fake")},
            "days": [{"day": day, **{k: counts[k] for k in pick}} for day, counts in days.items()],
            "stories": table, "live": use | {"on": config.LIVE_CALLS, "spent": round(use["used"] * live.PER_MINUTE, 2)}}
