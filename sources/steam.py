"""Steam: lifetime minutes per game.

Steam has no daily history, so we save the totals once a day and work out
daily play by subtracting yesterday's total (see stats.py).
"""

import os
from datetime import date

import httpx

NAME = "Gaming"
API = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"


def missing():
    if not (os.getenv("STEAM_API_KEY") and os.getenv("STEAM_ID")):
        return "Add STEAM_API_KEY and STEAM_ID to .env"


def fetch(since):
    response = httpx.get(API, timeout=30, params={
        "key": os.environ["STEAM_API_KEY"], "steamid": os.environ["STEAM_ID"],
        "include_appinfo": 1, "include_played_free_games": 1, "format": "json",
    })
    response.raise_for_status()
    games = response.json()["response"].get("games")
    if games is None:
        raise RuntimeError("Steam returned no games. Set 'Game details' to public in your privacy settings.")

    today = date.today().isoformat()
    return [{"day": today, "name": "total_minutes", "label": game["name"], "value": game["playtime_forever"]}
            for game in games], []
