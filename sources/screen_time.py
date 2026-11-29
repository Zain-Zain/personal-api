"""Screen Time, imported by hand. Apple has no API that lets us download it.

Put rows in data/screen_time.csv:

    day,app,minutes
    2026-01-15,Instagram,42
    2026-01-15,Total,260

A "Total" row is optional; without it the day's total is the sum of the apps.
"""

import csv

import db

NAME = "iPhone Screen Time"
REPLACES_DAYS = True  # the file wins: re-importing a day replaces everything on it


def csv_file():
    return db.data_dir() / "screen_time.csv"


def missing():
    if not csv_file().exists():
        return "Create data/screen_time.csv (columns: day,app,minutes)"


def fetch(since):
    metrics = []
    with open(csv_file(), newline="", encoding="utf-8-sig") as file:
        for number, row in enumerate(csv.DictReader(file), start=2):
            try:
                day = db.check_day(row["day"].strip())
                app = row["app"].strip()
                minutes = float(row["minutes"])
            except (KeyError, AttributeError, TypeError, ValueError):
                raise RuntimeError(f"screen_time.csv line {number}: expected day,app,minutes")
            if not app or not 0 <= minutes <= 1440:
                raise RuntimeError(f"screen_time.csv line {number}: need an app name and 0-1440 minutes")
            metrics.append({"day": day, "name": "app_minutes", "label": app, "value": minutes})
    return metrics, []
