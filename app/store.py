"""SQLite persistence for calls, execution logs and player history."""

import json
import sqlite3
import time
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id TEXT PRIMARY KEY,
    player TEXT NOT NULL,
    scenario TEXT NOT NULL,
    legit INTEGER NOT NULL,
    tactic TEXT NOT NULL,
    status TEXT NOT NULL,
    outcome TEXT,
    state TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    kind TEXT NOT NULL,
    ms INTEGER NOT NULL,
    detail TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS live_use (
    call_id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    player TEXT,
    network TEXT,
    seconds REAL NOT NULL,
    free INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS visitors (
    player TEXT PRIMARY KEY,
    tried INTEGER NOT NULL DEFAULT 0,
    seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tally (
    day TEXT NOT NULL,
    name TEXT NOT NULL,
    count REAL NOT NULL,
    PRIMARY KEY (day, name)
);
CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_calls_player ON calls(player, created);
CREATE INDEX IF NOT EXISTS idx_events_call ON events(call_id, id);
"""


_prepared: set[str] = set()


@contextmanager
def _db():
    """Write-ahead logging without a disk sync per event. A dozen small writes per reply must not be heard as a pause."""
    path = str(config.DB_PATH)
    fresh = path not in _prepared or not config.DB_PATH.exists()
    if fresh:
        config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        if fresh:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            _prepared.add(path)
        conn.execute("PRAGMA synchronous=NORMAL")
        yield conn
        conn.commit()
    finally:
        conn.close()


def log(call_id: str, agent: str, kind: str, ms: int, detail: dict) -> None:
    with _db() as db:
        db.execute(
            "INSERT INTO events(call_id, agent, kind, ms, detail, created) VALUES (?,?,?,?,?,?)",
            (call_id, agent, kind, ms, json.dumps(detail, ensure_ascii=False), time.time()),
        )


def settings() -> dict[str, str]:
    with _db() as db:
        return {row["name"]: row["value"] for row in db.execute("SELECT name, value FROM settings")}


def save_settings(values: dict) -> None:
    with _db() as db:
        db.executemany("INSERT INTO settings VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                       [(name, str(value)) for name, value in values.items()])


def tally(counts: dict[str, float]) -> None:
    """Add to today's counts. They hold no names, words or ids, so they outlive the calls."""
    with _db() as db:
        db.executemany("INSERT INTO tally VALUES (?,?,?) ON CONFLICT(day, name) DO UPDATE SET count=count+excluded.count",
                       [(time.strftime("%Y-%m-%d"), name, count) for name, count in counts.items()])


def events(call_id: str) -> list[dict]:
    with _db() as db:
        rows = db.execute("SELECT * FROM events WHERE call_id=? ORDER BY id", (call_id,)).fetchall()
    return [{**dict(row), "detail": json.loads(row["detail"])} for row in rows]


def save_call(state: dict) -> None:
    with _db() as db:
        db.execute(
            """INSERT INTO calls(id, player, scenario, legit, tactic, status, outcome, state, created)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 status=excluded.status, outcome=excluded.outcome, state=excluded.state""",
            (state["id"], state["player"], state["scenario"], int(state["legit"]), state["tactic"],
             state["status"], state.get("outcome"), json.dumps(state, ensure_ascii=False),
             state["created"]),
        )


def load_call(call_id: str) -> dict | None:
    with _db() as db:
        row = db.execute("SELECT state FROM calls WHERE id=?", (call_id,)).fetchone()
    return json.loads(row["state"]) if row else None


def history(player: str, limit: int = 12) -> list[dict]:
    """Return the player's recent calls, newest first."""
    with _db() as db:
        rows = db.execute(
            """SELECT scenario, legit, tactic, status, outcome FROM calls
               WHERE player=? ORDER BY created DESC LIMIT ?""", (player, limit)).fetchall()
    return [dict(row) for row in rows]


def count_since(moment: float, voiced: bool = False) -> int:
    """Calls started since this moment, or only those given the cloud voice."""
    with _db() as db:
        return db.execute("SELECT COUNT(*) FROM calls WHERE created >= ?"
                          + (" AND json_extract(state, '$.voiced')" if voiced else ""), (moment,)).fetchone()[0]


def forget(days: int) -> int:
    """Delete calls older than this many days, with everything recorded about them.

    The daily counts stay, because they hold no names, words or ids."""
    before = time.time() - days * 86400
    with _db() as db:
        db.execute("DELETE FROM visitors WHERE seen < ?", (before,))
        db.execute("UPDATE live_use SET player=NULL, network=NULL WHERE day < ?", (time.strftime("%Y-%m-%d", time.localtime(before)),))
        db.execute("DELETE FROM events WHERE call_id IN (SELECT id FROM calls WHERE created < ?)", (before,))
        return db.execute("DELETE FROM calls WHERE created < ?", (before,)).rowcount
