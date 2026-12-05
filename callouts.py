"""rules for turning numbers red/orange"""

from datetime import date, timedelta

# (series, condition, tone, message), first match wins. critical = red, warn = orange
# message is just for screen readers
LIMIT_NOTES = [
    ("recovery", lambda v: v < 34, "critical", "Low recovery — take it easy today."),
    ("sleep_hours", lambda v: v < 6, "warn", "Short night."),
    ("steps", lambda v: v < 4000, "warn", "Quiet day so far."),
]

# flagged when well above my own average. value = min minutes worth flagging
ABOVE_AVERAGE = {"screen_minutes": 60, "gaming_minutes": 60}
HOW_FAR_ABOVE = 1.25  # 25% over average

# only about today, don't flag yesterday's number
TODAY_ONLY = {"steps", "gaming_minutes"}


def for_numbers(series, today=None):
    # series is {name: {day: value}}
    today = today or date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    month_ago = (today - timedelta(days=30)).isoformat()

    def recent(name):
        days = series.get(name)
        if not days:
            return None
        day = max(days)
        oldest_allowed = today.isoformat() if name in TODAY_ONLY else yesterday
        return (day, days[day]) if day >= oldest_allowed else None

    notes = {}
    for name, applies, tone, text in LIMIT_NOTES:
        latest = recent(name)
        if latest and name not in notes and applies(latest[1]):
            notes[name] = {"tone": tone, "text": text}

    for name, smallest in ABOVE_AVERAGE.items():
        latest = recent(name)
        if not latest:
            continue
        day, value = latest
        before = [v for d, v in series[name].items() if month_ago <= d < day]
        # less than a week isn't really an average
        if len(before) >= 7 and value >= smallest and value > HOW_FAR_ABOVE * sum(before) / len(before):
            notes[name] = {"tone": "warn", "text": "Above your 30-day average."}
    return notes
