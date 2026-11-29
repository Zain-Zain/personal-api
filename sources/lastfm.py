"""Last.fm: every song you've played (each play is called a "scrobble").

We only download the raw history. Top artists, tracks and albums are counted
from it with SQL, so any time period works.
"""

import os
import time
from datetime import datetime, timezone

import httpx

NAME = "Last.fm"
API = "https://ws.audioscrobbler.com/2.0/"


def missing():
    if not (os.getenv("LASTFM_USERNAME") and os.getenv("LASTFM_API_KEY")):
        return "Add LASTFM_USERNAME and LASTFM_API_KEY to .env"


def convert(tracks):
    events = []
    for track in tracks:
        if "date" not in track:  # the song playing right now has no timestamp yet
            continue
        timestamp = int(track["date"]["uts"])
        artist = track["artist"]["#text"]
        events.append({
            "external_id": f"{timestamp}|{artist}|{track['name']}",
            "started_at": datetime.fromtimestamp(timestamp, timezone.utc).isoformat(),
            "kind": "play",
            "title": track["name"],
            "data": {"artist": artist, "album": track["album"]["#text"]},
        })
    return events


def fetch(since):
    params = {"method": "user.getrecenttracks", "user": os.environ["LASTFM_USERNAME"],
              "api_key": os.environ["LASTFM_API_KEY"], "format": "json", "limit": 200, "page": 1}
    if since:
        params["from"] = int(since.timestamp())

    events = []
    # shortcut: a failure part-way through a huge first download saves nothing;
    # save page by page if that ever happens.
    with httpx.Client(timeout=30) as client:
        while True:
            response = client.get(API, params=params)
            response.raise_for_status()
            body = response.json()
            if "error" in body:
                raise RuntimeError(f"Last.fm: {body.get('message')}")
            page = body["recenttracks"]
            tracks = page.get("track", [])
            events += convert([tracks] if isinstance(tracks, dict) else tracks)  # one track isn't a list
            if params["page"] >= int(page["@attr"]["totalPages"]):
                return [], events
            params["page"] += 1
            time.sleep(0.25)  # be polite to the API
