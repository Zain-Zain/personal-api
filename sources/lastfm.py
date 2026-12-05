"""last.fm scrobbles. just the raw history, top artists/tracks are done in sql"""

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
        if "date" not in track:  # now playing track has no timestamp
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
    # TODO: if the first big download fails halfway nothing is saved, could save per page
    with httpx.Client(timeout=30) as client:
        while True:
            response = client.get(API, params=params)
            response.raise_for_status()
            body = response.json()
            if "error" in body:
                raise RuntimeError(f"Last.fm: {body.get('message')}")
            page = body["recenttracks"]
            tracks = page.get("track", [])
            events += convert([tracks] if isinstance(tracks, dict) else tracks)  # single track comes back as a dict not a list
            if params["page"] >= int(page["@attr"]["totalPages"]):
                return [], events
            params["page"] += 1
            time.sleep(0.25)  # rate limit
