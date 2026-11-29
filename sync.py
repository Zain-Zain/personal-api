"""Collect data from your accounts.

    python sync.py               sync everything that's set up
    python sync.py github        sync one source
    python sync.py whoop-login   one-off WHOOP login

To add a new source: write sources/yourthing.py with NAME, missing() and
fetch(since) -> (metrics, events), then add it to SOURCES below.
"""

import fcntl
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from dotenv import load_dotenv

import db
from sources import claude_code, github, lastfm, screen_time, steam, whoop

SOURCES = {
    "whoop": whoop,
    "lastfm": lastfm,
    "screen_time": screen_time,
    "github": github,
    "claude_code": claude_code,
    "steam": steam,
}


def safe_error(error):
    """An error message that is safe to store and show.

    Some APIs put the key in the URL, and httpx puts the URL in its messages,
    so we never use those messages directly.
    """
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code} from {error.request.url.host}"
    if isinstance(error, RuntimeError):
        return str(error)  # messages we wrote ourselves
    return type(error).__name__


def run(name):
    source = SOURCES[name]
    if source.missing():
        print(f"{source.NAME}: skipped. {source.missing()}")
        return

    # Only ask for new data, with a week of overlap because scores get updated late.
    with db.connect() as conn:
        last = db.last_success(conn, name)
    since = datetime.fromisoformat(last) - timedelta(days=7) if last else None

    try:
        metrics, events = source.fetch(since)
        with db.connect() as conn:
            if getattr(source, "REPLACES_DAYS", False):  # so fixed typos don't linger
                conn.executemany("DELETE FROM metrics WHERE source = ? AND day = ?",
                                 {(name, metric["day"]) for metric in metrics})
            rows = db.save(conn, name, metrics, events)
            db.log_sync(conn, name, "ok", rows=rows)
        print(f"{source.NAME}: saved {rows} rows")
    except Exception as error:  # one broken source shouldn't stop the others
        with db.connect() as conn:
            db.log_sync(conn, name, "error", safe_error(error))
        print(f"{source.NAME}: failed. {safe_error(error)}")


def main(args):
    load_dotenv(Path(__file__).parent / ".env")
    os.environ.pop("TELEMETRY_DEMO", None)  # never write real data into the mock database

    if args == ["whoop-login"]:
        whoop.login()
        return
    unknown = [name for name in args if name not in SOURCES]
    if unknown:
        sys.exit(f"Unknown source: {unknown[0]}. Choose from: {', '.join(SOURCES)}")

    # Stop two syncs running at once (WHOOP refresh tokens can only be used once).
    with open(db.data_dir() / "sync.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("Another sync is already running.")
        for name in args or SOURCES:
            run(name)


if __name__ == "__main__":
    main(sys.argv[1:])
