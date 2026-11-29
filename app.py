"""The web server: serves the dashboard and the REST API.

    python app.py          your real data
    python app.py --demo   30 days of made-up data
"""

import argparse
import os
import secrets
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import callouts
import db
import mock
import stats
import sync

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")

LOCAL_HOSTS = ["127.0.0.1", "localhost"]
PUBLIC_HOST = "api.zainsajid.dev"  # the online copy; publish.py asks for pages under this name

app = FastAPI(title="Telemetry")
# Only answer requests addressed to this computer or the public address. Without this,
# any website could trick your browser into reading your data (DNS rebinding).
app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS + [PUBLIC_HOST])


def is_local(request):
    """True only for you on this computer. Visitors, and publish.py on their behalf, see less."""
    return request.url.hostname in LOCAL_HOSTS and "cf-connecting-ip" not in request.headers

Days = Query(30, ge=1, le=3660)


def first_day(days):
    return (date.today() - timedelta(days=days - 1)).isoformat()


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/summary")
def summary():
    """The last month of each series, plus which numbers need a look."""
    with db.connect() as conn:
        series = stats.daily(conn, first_day(31))  # today plus 30 days to average
    return {"demo": db.is_demo(), "today": date.today().isoformat(), "series": series,
            "callouts": callouts.for_numbers(series)}


@app.get("/api/history")
def history(days: int = Days):
    with db.connect() as conn:
        series = stats.daily(conn, first_day(days))
    return {"start": first_day(days), "today": date.today().isoformat(), "series": series}


def detail(query, days):
    with db.connect() as conn:
        return query(conn, first_day(days))


@app.get("/api/music")
def music(days: int = Days):
    return detail(stats.music, days)


@app.get("/api/github")
def github(days: int = Days):
    return detail(stats.github, days)


@app.get("/api/steam")
def steam(days: int = Days):
    return detail(stats.steam, days)


# A source that hasn't synced for this long needs running again.
STALE_AFTER = timedelta(days=2)


def source_status(set_up, last_success, failed):
    """The word shown for each source: Connected, Update or Not connected."""
    if not set_up and not last_success:
        return "Not connected"
    if failed or not last_success or datetime.now(timezone.utc) - datetime.fromisoformat(last_success) > STALE_AFTER:
        return "Update"
    return "Connected"


@app.get("/api/integrations")
def integrations():
    result = []
    with db.connect() as conn:
        for key, source in sync.SOURCES.items():
            latest = conn.execute(
                "SELECT status, message FROM sync_runs WHERE source = ? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
            todo = source.missing()
            last_success = db.last_success(conn, key)
            failed = latest is not None and latest["status"] == "error"
            result.append({
                "name": source.NAME,
                "status": source_status(todo is None, last_success, failed),
                "last_success": last_success,
                "error": latest["message"] if failed else None,
                "todo": todo,
            })
    return result


class Metric(BaseModel):
    day: date
    name: str = Field(min_length=1, max_length=64)
    label: str = Field("", max_length=200)
    value: float = Field(allow_inf_nan=False)


class Submission(BaseModel):
    source: str = Field(pattern=r"^[a-z_]{1,32}$")
    metrics: list[Metric] = Field(min_length=1, max_length=10000)


@app.post("/api/data")
def submit(request: Request, submission: Submission, authorization: str = Header("")):
    """Send in numbers yourself, e.g. from a script. Needs DATA_TOKEN."""
    if not is_local(request):
        raise HTTPException(403, "Data can only be sent from this computer")
    token = os.getenv("DATA_TOKEN")
    if not token:
        raise HTTPException(503, "Set DATA_TOKEN in .env to turn this on")
    if not secrets.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "Wrong or missing token")
    if db.is_demo():
        raise HTTPException(409, "Not available in demo mode")

    metrics = [{**metric.model_dump(), "day": metric.day.isoformat()} for metric in submission.metrics]
    with db.connect() as conn:
        saved = db.save(conn, submission.source, metrics)
        db.log_sync(conn, submission.source, "ok", rows=saved)
    return {"saved": saved}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="show made-up data")
    parser.add_argument("--port", type=int, default=8000)
    options = parser.parse_args()
    if options.demo:
        os.environ["TELEMETRY_DEMO"] = "1"
        mock.generate()  # rebuilt each time so the dates end today
    else:
        os.environ.pop("TELEMETRY_DEMO", None)
    uvicorn.run(app, host="127.0.0.1", port=options.port)  # this computer only
