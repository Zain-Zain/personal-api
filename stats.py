"""The SQL that turns stored rows into what the dashboard shows."""

import json

SOCIAL_APPS = ("instagram", "tiktok", "snapchat", "x", "twitter", "facebook", "reddit",
               "whatsapp", "discord", "youtube", "threads", "bereal")

# Gaps longer than this between Claude Code messages count as time away.
IDLE_MINUTES = 5

# Steam only gives lifetime totals, so a day's play is today's total minus the previous one.
# A day with no sync gets added to the next day that has one.
STEAM_PLAYED = """
    SELECT day, label, value - LAG(value) OVER (PARTITION BY label ORDER BY day) AS minutes
    FROM metrics WHERE source = 'steam' AND name = 'total_minutes'
"""


def pairs(conn, sql, params):
    """Run a query returning (day, value) rows and give back {day: value}."""
    return {row[0]: row[1] for row in conn.execute(sql, params) if row[1] is not None}


def daily(conn, start):
    """Every daily series from `start` onwards: {name: {day: value}}."""
    series = {}

    for row in conn.execute(
            "SELECT day, name, value FROM metrics WHERE source = 'whoop' AND day >= ? ORDER BY day", (start,)):
        series.setdefault(row["name"], {})[row["day"]] = row["value"]

    # Use the "Total" row if there is one, otherwise add up the apps.
    series["screen_minutes"] = pairs(conn, """
        SELECT day, COALESCE(SUM(CASE WHEN lower(label) = 'total' THEN value END), SUM(value))
        FROM metrics WHERE source = 'screen_time' AND name = 'app_minutes' AND day >= ?
        GROUP BY day""", (start,))

    marks = ",".join("?" * len(SOCIAL_APPS))
    series["social_minutes"] = pairs(conn, f"""
        SELECT day, SUM(CASE WHEN lower(label) IN ({marks}) THEN value ELSE 0 END)
        FROM metrics WHERE source = 'screen_time' AND name = 'app_minutes' AND day >= ?
        GROUP BY day""", (*SOCIAL_APPS, start))

    count = "SELECT day, COUNT(*) FROM events WHERE source = ? AND day >= ? GROUP BY day"
    series["tracks"] = pairs(conn, count, ("lastfm", start))
    series["commits"] = pairs(conn, count, ("github", start))
    series["claude_prompts"] = pairs(conn, """
        SELECT day, SUM(json_extract(data, '$.prompt'))
        FROM events WHERE source = 'claude_code' AND day >= ? GROUP BY day""", (start,))

    series["claude_sessions"] = pairs(conn, """
        SELECT day, COUNT(DISTINCT json_extract(data, '$.session'))
        FROM events WHERE source = 'claude_code' AND day >= ? GROUP BY day""", (start,))

    # Estimate: add up the gaps between messages, ignoring long ones. Sessions running
    # side by side share one timeline, so overlapping time isn't counted twice.
    series["claude_minutes"] = pairs(conn, """
        SELECT day, ROUND(SUM(CASE WHEN gap <= ? THEN gap ELSE 0 END))
        FROM (SELECT day, (julianday(started_at) - julianday(
                  LAG(started_at) OVER (PARTITION BY day ORDER BY started_at))) * 1440 AS gap
              FROM events WHERE source = 'claude_code' AND day >= ?)
        GROUP BY day""", (IDLE_MINUTES, start))

    series["claude_files"] = pairs(conn, """
        SELECT day, COUNT(DISTINCT file.value)
        FROM events, json_each(events.data, '$.files') AS file
        WHERE source = 'claude_code' AND day >= ? GROUP BY day""", (start,))

    series["claude_commits"] = pairs(conn, """
        SELECT day, SUM(json_extract(data, '$.commits'))
        FROM events WHERE source = 'claude_code' AND day >= ? GROUP BY day""", (start,))

    series["gaming_minutes"] = pairs(conn, f"""
        SELECT day, SUM(MAX(minutes, 0)) FROM ({STEAM_PLAYED})
        WHERE day >= ? GROUP BY day""", (start,))

    return series


def rows(conn, sql, params=()):
    return [dict(row) for row in conn.execute(sql, params)]


def workouts(conn, start):
    found = rows(conn, """SELECT day, title, data FROM events WHERE source = 'whoop' AND day >= ?
                          ORDER BY started_at DESC LIMIT 20""", (start,))
    return {"workouts": [{"day": w["day"], "sport": w["title"], **json.loads(w["data"])} for w in found]}


def screen_time(conn, start):
    where = ("FROM metrics WHERE source = 'screen_time' AND name = 'app_minutes' "
             "AND lower(label) != 'total' AND day >= ?")
    apps = rows(conn, f"SELECT label AS name, SUM(value) AS value {where} GROUP BY label ORDER BY value DESC LIMIT 10",
                (start,))
    # Day-by-day numbers for the three most used apps.
    over_time = {app["name"]: pairs(conn, f"SELECT day, value {where} AND label = ?", (start, app["name"]))
                 for app in apps[:3]}
    return {"top_apps": apps, "over_time": over_time}


def music(conn, start):
    where = "FROM events WHERE source = 'lastfm' AND day >= ?"
    artist = "json_extract(data, '$.artist')"
    album = "json_extract(data, '$.album')"
    return {
        "total_all_time": conn.execute("SELECT COUNT(*) FROM events WHERE source = 'lastfm'").fetchone()[0],
        "top_artists": rows(conn, f"SELECT {artist} AS name, COUNT(*) AS value {where} "
                                  "GROUP BY 1 ORDER BY 2 DESC LIMIT 10", (start,)),
        "top_tracks": rows(conn, f"SELECT title || ' by ' || {artist} AS name, COUNT(*) AS value {where} "
                                 "GROUP BY 1 ORDER BY 2 DESC LIMIT 10", (start,)),
        "top_albums": rows(conn, f"SELECT {album} || ' by ' || {artist} AS name, COUNT(*) AS value {where} "
                                 f"AND {album} != '' GROUP BY 1 ORDER BY 2 DESC LIMIT 10", (start,)),
        "recent": rows(conn, f"SELECT started_at, title, {artist} AS artist {where} "
                             "ORDER BY started_at DESC LIMIT 15", (start,)),
    }


def github(conn, start):
    where = "FROM events WHERE source = 'github' AND day >= ?"
    repo = "json_extract(data, '$.repo')"
    return {
        "total_all_time": conn.execute("SELECT COUNT(*) FROM events WHERE source = 'github'").fetchone()[0],
        "repos": rows(conn, f"SELECT {repo} AS name, COUNT(*) AS value {where} GROUP BY 1 ORDER BY 2 DESC", (start,)),
        "recent": rows(conn, f"SELECT day, title, {repo} AS repo {where} ORDER BY started_at DESC LIMIT 15", (start,)),
    }


def claude_code(conn, start):
    return {
        "total_sessions": conn.execute(
            "SELECT COUNT(DISTINCT json_extract(data, '$.session')) FROM events "
            "WHERE source = 'claude_code' AND day >= ?", (start,)).fetchone()[0],
        "projects": rows(conn, """
            SELECT title AS name, SUM(json_extract(data, '$.prompt')) AS prompts,
                   COUNT(DISTINCT json_extract(data, '$.session')) AS sessions
            FROM events WHERE source = 'claude_code' AND day >= ?
            GROUP BY title ORDER BY COUNT(*) DESC LIMIT 10""", (start,)),
    }


def steam(conn, start):
    return {"top_games": rows(conn, f"""
        SELECT label AS name, SUM(minutes) AS value FROM ({STEAM_PLAYED})
        WHERE day >= ? AND minutes > 0 GROUP BY label ORDER BY value DESC LIMIT 10""", (start,))}
