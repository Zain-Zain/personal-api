"""The SQL that turns stored rows into what the dashboard shows."""

SOCIAL_APPS = ("instagram", "tiktok", "snapchat", "x", "twitter", "facebook", "reddit",
               "whatsapp", "discord", "youtube", "threads", "bereal")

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
    series["gaming_minutes"] = pairs(conn, f"""
        SELECT day, SUM(MAX(minutes, 0)) FROM ({STEAM_PLAYED})
        WHERE day >= ? GROUP BY day""", (start,))

    return series


def rows(conn, sql, params=()):
    return [dict(row) for row in conn.execute(sql, params)]


def music(conn, start):
    where = "FROM events WHERE source = 'lastfm' AND day >= ?"
    artist = "json_extract(data, '$.artist')"
    album = "json_extract(data, '$.album')"
    return {
        "top_artists": rows(conn, f"SELECT {artist} AS name, COUNT(*) AS value {where} "
                                  "GROUP BY 1 ORDER BY 2 DESC LIMIT 10", (start,)),
        "top_tracks": rows(conn, f"SELECT title || ' by ' || {artist} AS name, COUNT(*) AS value {where} "
                                 "GROUP BY 1 ORDER BY 2 DESC LIMIT 10", (start,)),
        "top_albums": rows(conn, f"SELECT {album} || ' by ' || {artist} AS name, COUNT(*) AS value {where} "
                                 f"AND {album} != '' GROUP BY 1 ORDER BY 2 DESC LIMIT 10", (start,)),
    }


def github(conn, start):
    where = "FROM events WHERE source = 'github' AND day >= ?"
    repo = "json_extract(data, '$.repo')"
    return {
        "total_all_time": conn.execute("SELECT COUNT(*) FROM events WHERE source = 'github'").fetchone()[0],
        "repos": rows(conn, f"SELECT {repo} AS name, COUNT(*) AS value {where} GROUP BY 1 ORDER BY 2 DESC", (start,)),
    }


def steam(conn, start):
    return {"top_games": rows(conn, f"""
        SELECT label AS name, SUM(minutes) AS value FROM ({STEAM_PLAYED})
        WHERE day >= ? AND minutes > 0 GROUP BY label ORDER BY value DESC LIMIT 10""", (start,))}
