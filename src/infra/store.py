"""The demo's stand-in for each domain's own database, plus demo toggles.

Each domain writes only its own tables. One SQLite file keeps the demo simple and
lets the dashboard read every domain's state; in production each domain owns its
own store.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager

from infra import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
  customer_id TEXT PRIMARY KEY, email TEXT, order_count INTEGER, lifetime_value REAL,
  segments TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS profile_writes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, step TEXT, attempt INTEGER,
  worker TEXT, at REAL);
CREATE TABLE IF NOT EXISTS codes (
  code TEXT PRIMARY KEY, event_id TEXT UNIQUE, customer_id TEXT, offer_id TEXT,
  status TEXT, reason TEXT, worker TEXT, at REAL);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, channel TEXT, recipient TEXT,
  subject TEXT, body TEXT, code TEXT, status TEXT, attempt INTEGER, worker TEXT, at REAL);
CREATE TABLE IF NOT EXISTS agent_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, mode TEXT, offer_id TEXT,
  channel TEXT, accepted INTEGER, worker TEXT, at REAL);
CREATE TABLE IF NOT EXISTS toggles (name TEXT PRIMARY KEY, value TEXT);
"""

DEFAULT_TOGGLES = {
    "profile_slow_seconds": 0,  # beat 4: segment step takes this long
    "provider_throttle": 0,  # beat 6: next N sends are throttled
    "provider_unsubscribe": False,  # beat 6: provider reports the recipient unsubscribed
    "model_mode": None,  # beat 7: mock, bedrock or anthropic; None means MODEL_MODE env
    "activation_on_lambda": False,  # beat 8 live: send on the Lambda Task Queue
}


def worker_tag() -> str:
    return os.environ.get("DEMO_WORKER_TAG", f"pid {os.getpid()}")


@contextmanager
def connect():
    config.STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.STORE_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
    finally:
        conn.close()


def init() -> None:
    with connect() as c:
        c.executescript(SCHEMA)


def reset() -> None:
    with connect() as c:
        c.executescript(SCHEMA)
        for t in ("profiles", "profile_writes", "codes", "messages", "agent_calls", "toggles"):
            c.execute(f"DELETE FROM {t}")


def get_toggle(name: str):
    init()
    with connect() as c:
        row = c.execute("SELECT value FROM toggles WHERE name=?", (name,)).fetchone()
    return json.loads(row["value"]) if row else DEFAULT_TOGGLES.get(name)


def set_toggle(name: str, value) -> None:
    init()
    with connect() as c:
        c.execute(
            "INSERT INTO toggles(name, value) VALUES(?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
            (name, json.dumps(value)),
        )


def toggles() -> dict:
    return {k: get_toggle(k) for k in DEFAULT_TOGGLES}


def execute(sql: str, args: tuple = ()) -> None:
    init()
    with connect() as c:
        c.execute(sql, args)


def execute_all(statements: list[tuple[str, tuple]]) -> None:
    """Run several statements in one transaction: all of them commit, or none."""
    init()
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            for sql, args in statements:
                c.execute(sql, args)
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


def query(sql: str, args: tuple = ()) -> list[dict]:
    init()
    with connect() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def now() -> float:
    return time.time()
