"""30 days of made-up data, written only to data/mock.db."""

import os
import random
from datetime import date, datetime, time, timedelta

import db

DAYS = 30
ARTISTS = {"Glass Harbour": "Tidal Rooms", "Night Tram": "Last Stop", "Mira Vale": "Paper Sun",
           "Low Orbit Club": "Apogee", "Sunday Static": "Soft Signal", "Kettle & Pine": "Cabin Tapes"}
SONGS = ["Undertow", "Platform Nine", "Slow Morning", "Satellite", "Afterglow", "Window Seat", "Harbour Lights"]
APPS = {"Instagram": 45, "YouTube": 55, "WhatsApp": 25, "Safari": 35, "Messages": 12, "Maps": 8, "Notes": 10}
REPOS = ["demo/telemetry", "demo/lecture-notes", "demo/portfolio"]
MESSAGES = ["fix date bug", "add chart", "tidy readme", "write tests", "handle empty data", "update styles"]
GAMES = ["Orbit Miner", "Hollow Garden", "Dungeon Ledger"]
SPORTS = ["running", "weightlifting", "walking", "football"]


def moment(day, hour):
    """A local time on that day, as an ISO string with timezone."""
    return (datetime.combine(day, time()) + timedelta(hours=hour)).astimezone().isoformat()


def generate():
    random.seed(7)  # same fake data every time
    (db.data_dir() / "mock.db").unlink(missing_ok=True)
    os.environ["TELEMETRY_DEMO"] = "1"

    data = {source: ([], []) for source in ("whoop", "screen_time", "lastfm", "github", "claude_code", "steam")}
    game_totals = {game: random.randint(300, 3000) for game in GAMES}
    today = date.today()

    # One extra earlier day so the first Steam difference exists.
    for offset in range(DAYS, -1, -1):
        day = today - timedelta(days=offset)
        iso = day.isoformat()
        weekend = day.weekday() >= 5

        for game in GAMES:
            if random.random() < (0.45 if weekend else 0.2):
                game_totals[game] += random.randint(20, 90)
            data["steam"][0].append({"day": iso, "name": "total_minutes", "label": game, "value": game_totals[game]})
        if offset == DAYS:
            continue

        sleep = random.uniform(5.5, 8.8)
        recovery = max(8, min(98, int(random.gauss(35 + (sleep - 5.5) * 14, 12))))
        whoop = {
            "sleep_hours": sleep, "deep_hours": sleep * 0.2, "rem_hours": sleep * 0.24,
            "light_hours": sleep * 0.56, "awake_hours": random.uniform(0.2, 0.9),
            "sleep_performance": min(100, sleep / 8 * 100), "sleep_efficiency": random.uniform(84, 96),
            "sleep_consistency": random.uniform(55, 88), "respiratory_rate": random.uniform(14.2, 15.8),
            "recovery": recovery, "resting_hr": 64 - recovery / 12 + random.uniform(-2, 2),
            "hrv": 40 + recovery / 2 + random.uniform(-6, 6), "strain": random.uniform(5, 16),
            "steps": random.randint(3000, 14000), "calories": random.randint(1900, 3100),
        }
        data["whoop"][0].extend({"day": iso, "name": name, "value": round(value, 2)} for name, value in whoop.items())
        if random.random() < 0.45:
            data["whoop"][1].append({
                "external_id": f"mock-{iso}", "started_at": moment(day, 17), "kind": "workout",
                "title": random.choice(SPORTS),
                "data": {"minutes": random.randint(25, 80), "strain": round(random.uniform(6, 14), 1),
                         "calories": random.randint(180, 650)},
            })

        for app, usual in APPS.items():
            minutes = max(1, int(usual * random.uniform(0.4, 1.6) * (1.3 if weekend else 1)))
            data["screen_time"][0].append({"day": iso, "name": "app_minutes", "label": app, "value": minutes})

        for number in range(random.randint(8, 45)):
            artist = random.choices(list(ARTISTS), weights=[8, 6, 4, 3, 2, 1])[0]
            data["lastfm"][1].append({
                "external_id": f"mock-{iso}-{number}", "started_at": moment(day, 8 + number * 0.3), "kind": "play",
                "title": random.choice(SONGS), "data": {"artist": artist, "album": ARTISTS[artist]},
            })

        for number in range(random.choice([0, 0, 1, 2, 3, 4, 6])):
            data["github"][1].append({
                "external_id": f"mock-{iso}-{number}", "started_at": moment(day, 11 + number), "kind": "commit",
                "title": random.choice(MESSAGES), "data": {"repo": random.choice(REPOS)},
            })

        for session in range(random.choice([0, 1, 1, 2, 3])):
            project = random.choice(REPOS).split("/")[1]
            for number in range(random.randint(10, 60)):
                data["claude_code"][1].append({
                    "external_id": f"mock-{iso}-{session}-{number}",
                    "started_at": moment(day, 10 + session * 3 + number * 0.025), "kind": "message", "title": project,
                    "data": {"session": f"mock-{iso}-{session}", "prompt": number % 8 == 0,
                             "files": [f"file{random.randint(1, 8)}.py"] if random.random() < 0.15 else [],
                             "commits": 1 if random.random() < 0.02 else 0},
                })

    with db.connect() as conn:
        for source, (metrics, events) in data.items():
            db.save(conn, source, metrics, events)


if __name__ == "__main__":
    generate()
    print("Wrote data/mock.db")
