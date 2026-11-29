"""SQLite storage. Everything every source collects ends up in these three tables."""

import json
import math
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

SCHEMA = """
-- One number for one day, e.g. (2026-01-01, whoop, steps, '', 8432).
-- label is for numbers that need a second key, like the app or game name.
CREATE TABLE IF NOT EXISTS metrics (
    day        TEXT NOT NULL,
    source     TEXT NOT NULL,
    name       TEXT NOT NULL,
    label      TEXT NOT NULL DEFAULT '',
    value      REAL NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (day, source, name, label)
);

-- Things that happened at a moment: a song played, a commit, a workout.
-- The primary key is what stops the same thing being counted twice.
CREATE TABLE IF NOT EXISTS events (
    source      TEXT NOT NULL,
    external_id TEXT NOT NULL,
    started_at  TEXT NOT NULL,  -- UTC
    day         TEXT NOT NULL,  -- the date where it happened
    kind        TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT '',
    data        TEXT NOT NULL DEFAULT '{}',  -- extra details as JSON
    PRIMARY KEY (source, external_id)
);
CREATE INDEX IF NOT EXISTS events_by_day ON events (source, day);

CREATE TABLE IF NOT EXISTS sync_runs (
    id          INTEGER PRIMARY KEY,
    source      TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    status      TEXT NOT NULL,  -- 'ok' or 'error'
    message     TEXT NOT NULL DEFAULT '',
    rows        INTEGER NOT NULL DEFAULT 0
);
"""


def data_dir():
    """Folder for everything private: databases, tokens, imports."""
    path = Path(os.getenv("TELEMETRY_DATA") or Path(__file__).parent / "data")
    path.mkdir(exist_ok=True)
    os.chmod(path, 0o700)  # only your user account can open it
    return path


def is_demo():
    return os.getenv("TELEMETRY_DEMO") == "1"


@contextmanager
def connect():
    # Mock data lives in its own file so it can never mix with real data.
    name = "mock.db" if is_demo() else "telemetry.db"
    conn = sqlite3.connect(data_dir() / name)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()  # skipped if something raised, so a bad batch saves nothing
    finally:
        conn.close()


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_day(timestamp, offset=None):
    """Which date a timestamp falls on. offset is like '-05:00'; default is this computer's."""
    moment = datetime.fromisoformat(timestamp)
    zone = datetime.strptime(offset, "%z").tzinfo if offset else None
    return moment.astimezone(zone).date().isoformat()


def check_day(day):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError(f"day must look like YYYY-MM-DD, got {day!r}")
    return day


def save(conn, source, metrics=(), events=()):
    """Validate, standardise and store. Re-saving the same thing updates it in place.

    A metric with value None is skipped, so a gap in a later sync never wipes
    a number we already have.
    """
    saved = 0
    for metric in metrics:
        if metric["value"] is None:
            continue
        value = float(metric["value"])
        if not math.isfinite(value) or not metric["name"]:
            raise ValueError(f"bad metric: {metric}")
        conn.execute(
            """INSERT INTO metrics (day, source, name, label, value, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (day, source, name, label)
               DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
            (check_day(metric["day"]), source, metric["name"], metric.get("label", ""), value, now_utc()),
        )
        saved += 1

    for event in events:
        if not event["external_id"]:
            raise ValueError(f"event without an id from {source}")
        started = datetime.fromisoformat(event["started_at"]).astimezone(timezone.utc)
        day = event.get("day") or local_day(event["started_at"])
        conn.execute(
            """INSERT INTO events (source, external_id, started_at, day, kind, title, data)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (source, external_id)
               DO UPDATE SET started_at = excluded.started_at, day = excluded.day,
                             title = excluded.title, data = excluded.data""",
            (source, str(event["external_id"]), started.isoformat(timespec="seconds"), check_day(day),
             event["kind"], event.get("title") or "", json.dumps(event.get("data", {}))),
        )
        saved += 1
    return saved


def log_sync(conn, source, status, message="", rows=0):
    conn.execute(
        "INSERT INTO sync_runs (source, finished_at, status, message, rows) VALUES (?, ?, ?, ?, ?)",
        (source, now_utc(), status, message, rows),
    )


def last_success(conn, source):
    row = conn.execute(
        "SELECT MAX(finished_at) FROM sync_runs WHERE source = ? AND status = 'ok'", (source,)
    ).fetchone()
    return row[0]
