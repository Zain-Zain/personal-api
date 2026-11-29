"""WHOOP v2 API: sleep, recovery, strain, steps and workouts."""

import json
import os
import secrets
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

import db

NAME = "WHOOP"
AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
API = "https://api.prod.whoop.com/developer/v2"
SCOPES = "read:recovery read:cycles read:sleep read:workout offline"  # offline = refresh token


def token_file():
    return db.data_dir() / "whoop_tokens.json"


def redirect_uri():
    return os.getenv("WHOOP_REDIRECT_URI") or "http://localhost:8000/whoop/callback"


def missing():
    """What still needs doing before this can sync, or None if ready."""
    if not (os.getenv("WHOOP_CLIENT_ID") and os.getenv("WHOOP_CLIENT_SECRET")):
        return "Add WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET to .env"
    if not token_file().exists():
        return "Run: python sync.py whoop-login"


def token_request(fields):
    fields = {**fields, "client_id": os.environ["WHOOP_CLIENT_ID"], "client_secret": os.environ["WHOOP_CLIENT_SECRET"]}
    response = httpx.post(TOKEN_URL, data=fields, timeout=30)
    response.raise_for_status()
    tokens = response.json()

    # WHOOP replaces the refresh token every time, so save the new one straight away.
    # Write to a temp file (owner-only) then swap it in, so a crash can't leave half a file.
    temp = token_file().with_suffix(".tmp")
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(tokens, file)
    os.replace(temp, token_file())
    return tokens


def login():
    """One-off OAuth login. You approve in the browser, then paste the address back here."""
    if not (os.getenv("WHOOP_CLIENT_ID") and os.getenv("WHOOP_CLIENT_SECRET")):
        print(missing())
        return
    state = secrets.token_urlsafe(16)
    query = {"response_type": "code", "client_id": os.environ["WHOOP_CLIENT_ID"],
             "redirect_uri": redirect_uri(), "scope": SCOPES, "state": state}
    print("1. Open this link and approve:\n\n" + AUTH_URL + "?" + urlencode(query))
    print("\n2. Your browser lands on a page that may not load. Copy its full address.")
    pasted = input("3. Paste it here: ").strip()

    answer = parse_qs(urlparse(pasted).query)
    if answer.get("state") != [state] or "code" not in answer:
        print("That address doesn't match this login. Run the command again.")
        return
    token_request({"grant_type": "authorization_code", "code": answer["code"][0], "redirect_uri": redirect_uri()})
    print("WHOOP connected. Now run: python sync.py whoop")


def get_all(client, path, since):
    """Fetch every page of one collection."""
    params = {"limit": 25}
    if since:
        params["start"] = since.strftime("%Y-%m-%dT%H:%M:%SZ")
    records = []
    limited = 0
    while True:
        response = client.get(API + path, params=params)
        if response.status_code == 429:  # rate limited: wait and try the same page
            limited += 1
            if limited > 3:
                raise RuntimeError("WHOOP rate limit. Try again later.")
            time.sleep(60)
            continue
        response.raise_for_status()
        page = response.json()
        records += page["records"]
        if not page.get("next_token"):
            return records
        params["nextToken"] = page["next_token"]


def cycle_day(cycle):
    # A WHOOP cycle starts when you fall asleep, often the evening before the day it
    # describes. Adding 12 hours puts it on the day you were actually awake.
    start = datetime.fromisoformat(cycle["start"]) + timedelta(hours=12)
    return db.local_day(start.isoformat(), cycle.get("timezone_offset"))


def hours(milliseconds):
    return None if milliseconds is None else milliseconds / 3_600_000


def calories(kilojoules):
    return None if kilojoules is None else round(kilojoules / 4.184)


def convert(cycles, recoveries, sleeps, workouts):
    """Turn WHOOP's JSON into our metrics and events."""
    totals, events = {}, []

    # Two sleeps or cycles can land on one day. combine says how to merge them;
    # without it the later one wins.
    def add(day, name, value, combine=None):
        if value is None:
            return
        if combine and (day, name) in totals:
            value = combine(totals[day, name], value)
        totals[day, name] = value

    cycle_days = {}
    for cycle in cycles:
        day = cycle_days[cycle["id"]] = cycle_day(cycle)
        score = cycle.get("score") or {}  # missing while WHOOP is still scoring
        add(day, "steps", cycle.get("step_count"), lambda a, b: a + b)
        add(day, "strain", score.get("strain"), max)
        add(day, "calories", calories(score.get("kilojoule")), lambda a, b: a + b)

    sleep_days = {}
    def asleep(sleep):
        stages = (sleep.get("score") or {}).get("stage_summary") or {}
        return sum(stages.get(f"total_{kind}_sleep_time_milli", 0) for kind in ("slow_wave", "rem", "light"))

    # Shortest first, so the main sleep's percentages are the ones kept.
    for sleep in sorted(sleeps, key=asleep):
        day = sleep_days[sleep["id"]] = db.local_day(sleep["end"], sleep.get("timezone_offset"))  # wake-up day
        score = sleep.get("score")
        if sleep.get("nap") or not score:
            continue
        stages = score["stage_summary"]
        deep = stages["total_slow_wave_sleep_time_milli"]
        rem = stages["total_rem_sleep_time_milli"]
        light = stages["total_light_sleep_time_milli"]
        for name, milliseconds in [("sleep_hours", deep + rem + light), ("deep_hours", deep), ("rem_hours", rem),
                                   ("light_hours", light), ("awake_hours", stages["total_awake_time_milli"])]:
            add(day, name, hours(milliseconds), lambda a, b: a + b)
        add(day, "sleep_performance", score.get("sleep_performance_percentage"))
        add(day, "sleep_efficiency", score.get("sleep_efficiency_percentage"))
        add(day, "sleep_consistency", score.get("sleep_consistency_percentage"))
        add(day, "respiratory_rate", score.get("respiratory_rate"))

    for recovery in recoveries:
        score = recovery.get("score")
        if not score:
            continue
        day = (sleep_days.get(recovery.get("sleep_id")) or cycle_days.get(recovery["cycle_id"])
               or db.local_day(recovery["created_at"]))
        add(day, "recovery", score.get("recovery_score"))
        add(day, "resting_hr", score.get("resting_heart_rate"))
        add(day, "hrv", score.get("hrv_rmssd_milli"))

    for workout in workouts:
        score = workout.get("score") or {}
        length = datetime.fromisoformat(workout["end"]) - datetime.fromisoformat(workout["start"])
        events.append({
            "external_id": workout["id"], "started_at": workout["start"], "kind": "workout",
            "day": db.local_day(workout["start"], workout.get("timezone_offset")),
            "title": workout.get("sport_name") or "workout",
            "data": {"minutes": round(length.total_seconds() / 60), "strain": score.get("strain"),
                     "calories": calories(score.get("kilojoule"))},
        })
    metrics = [{"day": day, "name": name, "value": value} for (day, name), value in totals.items()]
    return metrics, events


def fetch(since):
    access_token = token_request({
        "grant_type": "refresh_token", "scope": "offline",
        "refresh_token": json.loads(token_file().read_text())["refresh_token"],
    })["access_token"]

    with httpx.Client(headers={"Authorization": f"Bearer {access_token}"}, timeout=30) as client:
        return convert(
            get_all(client, "/cycle", since),
            get_all(client, "/recovery", since),
            get_all(client, "/activity/sleep", since),
            get_all(client, "/activity/workout", since),
        )
