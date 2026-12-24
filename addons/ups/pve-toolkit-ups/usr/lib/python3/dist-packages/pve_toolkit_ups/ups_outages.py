"""Keep a log of the times a UPS ran on battery.

The history of readings covers about a day. This log keeps one line for
each power cut, so the last year stays visible. The collector updates it
from the saved readings after every run. Nothing is asked from the UPS.

A UPS also uses its battery when mains voltage is too low or too high,
so not every entry is a complete loss of mains power. A battery test
does not count. A power cut between two readings is not seen, because
NUT does not remember it.
"""

import json
import sqlite3
import stat
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from . import ups_history

SCHEMA = "ups-outages-v1"
# Subfolder of the history folder with one file for each UPS.
FOLDER = "outages"
# The log is shown for one year. Older lines are removed by number and
# not by age: a clock that is wrong once must not delete the log.
SHOWN_DAYS = 365
KEEP = 10000
# Most lines in one answer. The totals still count all of the year.
WINDOW = 500
# The totals are given for these numbers of days.
PERIODS = (30, SHOWN_DAYS)

APP_ID = 0x5550534F
VERSION = 1
# How long the UPS ran on battery is only known within limits:
# "min_seconds" adds up the time between consecutive readings on battery.
# It is sampled: a return of mains power between two is not noticed.
# "max_seconds" is the time between the last reading on mains power before
# and the first one after. It is empty while the power cut lasts, and when
# one of these two readings is missing or belongs to another boot.
# "enrolled" tells from which enrollment of the UPS name a line comes.
# "progress" has one row, see Progress.
TABLES = (
    "CREATE TABLE outages (id INTEGER PRIMARY KEY, enrolled TEXT NOT NULL, "
    "started TEXT NOT NULL, ended TEXT, min_seconds REAL NOT NULL, "
    "max_seconds REAL, lowest_charge REAL)",
    "CREATE TABLE progress (since TEXT NOT NULL, enrolled TEXT NOT NULL, "
    "stamp TEXT NOT NULL, battery INTEGER NOT NULL, boot TEXT, "
    "monotonic REAL, mains_boot TEXT, mains_monotonic REAL)",
)

# The line of the power cut that lasts now, if there is one.
OPEN = "ended IS NULL AND enrolled = ?"


class Sample(NamedTuple):
    """One saved reading, or a missing one, with its two clocks."""

    stamp: str
    reading: dict | None
    boot: str | None
    monotonic: float | None


class Progress(NamedTuple):
    """What the log already contains, and what the next sample needs.

    since is when the log begins. stamp, boot and monotonic belong to the
    newest sample, battery tells if it was a reading on battery. The last
    reading on mains power is kept apart, by its boot and steady clock.
    """

    since: str
    enrolled: str
    stamp: str = ""
    battery: bool = False
    boot: str | None = None
    monotonic: float | None = None
    mains_boot: str | None = None
    mains_monotonic: float | None = None


def on_battery(before: bool, reading: dict) -> bool:
    """Tell whether a UPS runs on battery because of its mains supply.

    A battery test (calibration) is not a power cut. Only a UPS that
    reports mains power ends one; any other state leaves it as it was.
    """
    if reading["mode"] == "online":
        return False
    if reading["mode"] == "battery" and not reading["calibrating"]:
        return True
    return before


def battery_seconds(last: Progress, now: Sample) -> float:
    """Return the time on battery between two samples in a row.

    It is 0 unless both are readings on battery of the same boot, at most
    GAP_SECONDS apart, and the wall clock was not moved in between. So
    time with a missing or refused reading is not counted.
    """
    if not last.battery:
        return 0
    before, after = (last.boot, last.monotonic), (now.boot, now.monotonic)
    wall = datetime.fromisoformat(now.stamp) - datetime.fromisoformat(
        last.stamp)
    events = ups_history.clock_events(before, after, wall.total_seconds(),
                                      True)
    seconds = ups_history.steady_seconds(before, after, events)
    if seconds is None or seconds > ups_history.GAP_SECONDS:
        return 0
    return seconds


def mains_seconds(last: Progress, now: Sample) -> float | None:
    """Return the time since the last reading on mains power, if known.

    The steady clock counts on without readings, but not over a reboot.
    """
    if last.mains_boot is None or last.mains_boot != now.boot:
        return None
    return round(now.monotonic - last.mains_monotonic, 6)


def check(db: sqlite3.Connection) -> None:
    """Accept only a log with the exact format of this version."""
    found = {sql for sql, in db.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL LIMIT 8")}
    if (db.execute("PRAGMA application_id").fetchone()[0] != APP_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != VERSION
            or found != set(TABLES)):
        raise ValueError("unrecognized log of power cuts")


def connect(path: Path, writable: bool) -> sqlite3.Connection:
    """Open the private log of one UPS. A writer creates a missing one."""
    if writable:
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.touch(mode=0o600)
    ups_history.private(path.parent, stat.S_IFDIR, 0o700)
    ups_history.private(path, stat.S_IFREG, 0o600)
    ups_history.check_file(path)
    uri = f"{path.absolute().as_uri()}?mode={'rw' if writable else 'ro'}"
    db = sqlite3.connect(uri, uri=True, timeout=2.0)
    try:
        db.execute("PRAGMA trusted_schema = OFF")
        ups_history.limit_time(db, ups_history.QUERY_SECONDS)
        if writable and not path.stat().st_size:
            with db:
                db.execute("BEGIN IMMEDIATE")
                for table in TABLES:
                    db.execute(table)
                db.execute(f"PRAGMA application_id = {APP_ID}")
                db.execute(f"PRAGMA user_version = {VERSION}")
        check(db)
        return db
    except Exception:
        db.close()
        raise


def new_samples(samples: sqlite3.Connection, stamp: str) -> list[Sample]:
    """Return what was saved after the given time, oldest first.

    The history itself refuses a sample that is not newer than the last.
    """
    return [Sample(row[0], json.loads(row[2]) if row[2] else None, *row[4:])
            for row in reversed(ups_history.history_rows(
                samples, ups_history.KEEP)) if row[0] > stamp]


def add(db: sqlite3.Connection, last: Progress, now: Sample) -> Progress:
    """Start, continue or end a power cut with one sample.

    A missing reading, a battery test or an unclear state changes no line,
    but the time around it is not counted as time on battery.
    """
    mode = now.reading["mode"] if now.reading else None
    battery = now.reading is not None and on_battery(False, now.reading)
    if battery:
        if not db.execute(f"SELECT 1 FROM outages WHERE {OPEN}",
                          (last.enrolled,)).fetchone():
            db.execute("INSERT INTO outages (enrolled, started, min_seconds) "
                       "VALUES (?, ?, 0)", (last.enrolled, now.stamp))
        charge = now.reading["charge_percent"]
        db.execute("UPDATE outages SET min_seconds = min_seconds + ?, "
                   "lowest_charge = COALESCE(MIN(lowest_charge, ?), "
                   f"lowest_charge, ?) WHERE {OPEN}",
                   (battery_seconds(last, now), charge, charge,
                    last.enrolled))
    last = last._replace(stamp=now.stamp, battery=battery, boot=now.boot,
                         monotonic=now.monotonic)
    if mode != "online":
        return last
    db.execute(f"UPDATE outages SET ended = ?, max_seconds = ? WHERE {OPEN}",
               (now.stamp, mains_seconds(last, now), last.enrolled))
    return last._replace(mains_boot=now.boot, mains_monotonic=now.monotonic)


def update(folder: Path, name: str, samples: sqlite3.Connection) -> None:
    """Bring the log of one UPS up to date with its saved readings.

    samples is the open history. Everything happens in one transaction
    that also notes the newest reading, so repeating it changes nothing
    and an interrupted run is made up for by the next one. After a new
    enrollment under the same name the log goes on, but an open line of
    the old one stays without an end, because nobody saw it.
    """
    enrolled = samples.execute("SELECT enrolled FROM enrollment").fetchone()[0]
    with closing(connect(folder / FOLDER / f"{name}.db", True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM progress").fetchone()
        last = Progress(*row) if row else None
        same = last is not None and last.enrolled == enrolled
        found = new_samples(samples, last.stamp if same else "")
        if not found:
            return
        if not same:
            last = Progress(last.since if last else found[0].stamp, enrolled)
        for sample in found:
            last = add(db, last, sample)
        db.execute("DELETE FROM progress")
        db.execute("INSERT INTO progress VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   last)
        db.execute("DELETE FROM outages WHERE id IN (SELECT id FROM outages "
                   "ORDER BY id DESC LIMIT -1 OFFSET ?)", (KEEP,))


def totals(rows: list[dict], now: datetime, days: int) -> dict:
    """Count the power cuts that started in the last days.

    An upper limit is given only if every one of them has one.
    """
    first = ups_history.utc_text(now - timedelta(days=days))
    recent = [row for row in rows
              if first <= row["started"] <= ups_history.utc_text(now)]
    least = [row["min_seconds"] for row in recent]
    most = [row["max_seconds"] for row in recent]
    known = None not in most
    return {"days": days, "count": len(recent),
            "min_seconds": round(sum(least), 3),
            "max_seconds": round(sum(most), 3) if known else None,
            "longest_min_seconds": max(least, default=0),
            "longest_max_seconds": max(most, default=0) if known else None}


def report(folder: Path, name: str, now: datetime) -> dict:
    """Return the power cuts of the last year, newest first, with totals.

    A log that does not exist yet is empty and has no "since".
    """
    first = ups_history.utc_text(now - timedelta(days=SHOWN_DAYS))
    since, found = None, []
    try:
        with closing(connect(folder / FOLDER / f"{name}.db", False)) as db:
            db.execute("BEGIN")
            row = db.execute("SELECT since FROM progress").fetchone()
            since = row[0] if row else None
            found = db.execute(
                "SELECT started, ended, min_seconds, max_seconds, "
                "lowest_charge, outages.enrolled != progress.enrolled "
                "FROM outages, progress WHERE started >= ? "
                "ORDER BY id DESC", (first,)).fetchall()
    except FileNotFoundError:
        pass
    rows = [{"started": started, "ended": ended,
             "min_seconds": round(least, 3),
             "max_seconds": None if most is None else round(most, 3),
             "lowest_charge_percent": charge,
             "earlier_enrollment": bool(earlier)}
            for started, ended, least, most, charge, earlier in found]
    return {"schema": SCHEMA, "device": name, "since": since,
            "reported_at": now.isoformat(), "outages": rows[:WINDOW],
            "totals": [totals(rows, now, days) for days in PERIODS]}
