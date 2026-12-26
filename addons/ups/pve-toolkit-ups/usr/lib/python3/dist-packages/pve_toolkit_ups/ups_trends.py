"""Keep hourly values of a UPS for charts of a month and a year.

The history of readings covers about a day. This file keeps the lowest,
the mean and the highest value of every hour for a year. The collector
updates it from the saved readings after every run. Nothing is asked from
the UPS, and the history itself is not changed.

Hours without readings have no values. How much of a time span has
readings is reported as well, so a gap is never filled with a guess.
"""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from . import ups_observation as ups
from .ups_store import Format, Sample, connect, enrollment, saved_samples
from .ups_store import seconds_between

SCHEMA = "ups-trend-v1"
# Subfolder of the history folder with one file for each UPS.
FOLDER = "trends"
HOUR = 3600
# The newest hours are kept, by number and not by age: a clock that is
# wrong once must not delete the values. One day more than a year.
KEEP_HOURS = 366 * 24
# Each chart has this many points, and each point covers this many hours.
PERIODS = {"month": (30 * 24, 1), "year": (365, 24)}
METRICS = tuple(name for name, _ in ups.METRICS.values())

# "total" adds up each value times the seconds it stands for, and
# "seconds" those seconds, so total / seconds is the mean over time.
KIND = Format(0x55505354, 1, (
    "CREATE TABLE hours (hour INTEGER NOT NULL, metric TEXT NOT NULL, "
    "low REAL NOT NULL, high REAL NOT NULL, total REAL NOT NULL, "
    "seconds REAL NOT NULL, PRIMARY KEY (hour, metric)) WITHOUT ROWID",
    "CREATE TABLE progress (since TEXT NOT NULL, enrolled TEXT NOT NULL, "
    "stamp TEXT NOT NULL, boot TEXT, monotonic REAL)",
))


class Progress(NamedTuple):
    """When the values begin, and the newest sample they contain."""

    since: str
    enrolled: str
    stamp: str = ""
    boot: str | None = None
    monotonic: float | None = None


def add(db: sqlite3.Connection, last: Progress, now: Sample) -> Progress:
    """Add one sample to its hour.

    A reading stands for the time since the sample before it. So frequent
    readings during a power cut do not count more than the others. After a
    gap this time is not known, and the reading stands for one second.
    """
    seconds = max(1, seconds_between(last, now))
    hour = int(datetime.fromisoformat(now.stamp).timestamp()) // HOUR
    values = [(name, (now.reading or {}).get(name)) for name in METRICS]
    db.executemany(
        "INSERT INTO hours VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (hour, metric) DO UPDATE SET "
        "low = MIN(low, excluded.low), high = MAX(high, excluded.high), "
        "total = total + excluded.total, "
        "seconds = seconds + excluded.seconds",
        [(hour, name, value, value, value * seconds, seconds)
         for name, value in values if value is not None])
    return last._replace(stamp=now.stamp, boot=now.boot,
                         monotonic=now.monotonic)


def update(folder: Path, name: str, samples: sqlite3.Connection) -> None:
    """Bring the hourly values of one UPS up to date.

    samples is the open history. One transaction adds all new readings and
    notes the newest one, so repeating it changes nothing and an
    interrupted run is made up for by the next one.
    """
    enrolled = enrollment(samples)
    path = folder / FOLDER / f"{name}.db"
    with closing(connect(path, KIND, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM progress").fetchone()
        last = Progress(*row) if row else None
        same = last is not None and last.enrolled == enrolled
        found = [sample for sample in saved_samples(samples)
                 if not same or sample.stamp > last.stamp]
        if not found:
            return
        if not same:
            last = Progress(last.since if last else found[0].stamp, enrolled)
        for sample in found:
            last = add(db, last, sample)
        db.execute("DELETE FROM progress")
        db.execute("INSERT INTO progress VALUES (?, ?, ?, ?, ?)", last)
        # GROUP BY and not DISTINCT: with DISTINCT, SQLite 3.46 of Debian 13
        # returns an hour here although there are fewer than KEEP_HOURS.
        db.execute("DELETE FROM hours WHERE hour <= (SELECT hour FROM hours "
                   "GROUP BY hour ORDER BY hour DESC LIMIT 1 OFFSET ?)",
                   (KEEP_HOURS,))


def series(rows: list[tuple], count: int, step: int) -> dict:
    """Arrange the values by metric, with null where there are none."""
    metrics = {name: {key: [None] * count for key in ("low", "mean", "high")}
               for name in METRICS}
    covered = [0.0] * count
    for index, name, low, mean, high, seconds in rows:
        for key, value in (("low", low), ("mean", mean), ("high", high)):
            metrics[name][key][index] = round(value, 1)
        covered[index] = max(covered[index], seconds)
    # Readings of one hour can reach a few seconds into the hour before.
    return {"metrics": metrics,
            "coverage_percent": [min(100, round(100 * seconds / step))
                                 for seconds in covered]}


def report(folder: Path, name: str, period: str, now: datetime) -> dict:
    """Return the values of the last 30 or 365 days, oldest first.

    The last point ends with the current hour, which is not over yet. A
    file that does not exist yet has no values and no "since".
    """
    count, hours = PERIODS[period]
    first = int(now.timestamp()) // HOUR + 1 - count * hours
    since, rows = None, []
    try:
        with closing(connect(folder / FOLDER / f"{name}.db", KIND,
                             False)) as db:
            db.execute("BEGIN")
            row = db.execute("SELECT since FROM progress").fetchone()
            since = row[0] if row else None
            rows = db.execute(
                "SELECT (hour - ?1) / ?2, metric, MIN(low), "
                "SUM(total) / SUM(seconds), MAX(high), SUM(seconds) "
                "FROM hours WHERE hour >= ?1 AND hour < ?1 + ?2 * ?3 "
                "GROUP BY 1, 2", (first, hours, count)).fetchall()
    except FileNotFoundError:
        pass
    start = datetime.fromtimestamp(first * HOUR, timezone.utc)
    return {"schema": SCHEMA, "device": name, "period": period,
            "since": since, "reported_at": now.isoformat(),
            "start": start.isoformat(), "step_seconds": hours * HOUR,
            **series(rows, count, hours * HOUR)}
