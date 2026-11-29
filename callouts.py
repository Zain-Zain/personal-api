"""What turns a number red or orange. Add a line here to add a new rule."""

from datetime import date, timedelta

# Fixed limits: (series, when it applies, tone, message). The first match for a series wins.
# Tones: "critical" is shown red, "warn" orange. The message is only for screen readers.
LIMIT_NOTES = [
    ("recovery", lambda v: v < 34, "critical", "Low recovery — take it easy today."),
    ("sleep_hours", lambda v: v < 6, "warn", "Short night."),
    ("steps", lambda v: v < 4000, "warn", "Quiet day so far."),
]

# Compared with your own average instead: flagged when well above it (and not tiny).
# series: smallest number of minutes worth mentioning
ABOVE_AVERAGE = {"screen_minutes": 60, "gaming_minutes": 60}
HOW_FAR_ABOVE = 1.25  # 25% over your average

# These are about today, so yesterday's number mustn't get a note.
TODAY_ONLY = {"steps", "gaming_minutes"}


def for_numbers(series, today=None):
    """{series name: note} for numbers that stand out. series is {name: {day: value}}."""
    today = today or date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    month_ago = (today - timedelta(days=30)).isoformat()

    def recent(name):
        """(day, value) of the latest number, if it's new enough to talk about."""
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
        # Under a week of history isn't much of an average.
        if len(before) >= 7 and value >= smallest and value > HOW_FAR_ABOVE * sum(before) / len(before):
            notes[name] = {"tone": "warn", "text": "Above your 30-day average."}
    return notes
