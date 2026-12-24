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
# "seconds" is the time measured between readings. "exact" is 0 when
# readings were missing at the start, at the end or in between; then the
# time on battery was longer. "ended" is empty while it lasts.
# "progress" has one row: when the log begins, and the newest reading
# that is already in it, with its boot and steady clock.
TABLES = (
    "CREATE TABLE outages (started TEXT PRIMARY KEY, ended TEXT, "
    "seconds REAL NOT NULL, exact INTEGER NOT NULL, lowest_charge REAL)",
    "CREATE TABLE progress (since TEXT NOT NULL, stamp TEXT NOT NULL, "
    "boot TEXT, monotonic REAL)",
)


class Moment(NamedTuple):
    """When a reading was taken, by the wall clock and the steady clock."""

    stamp: str
    boot: str | None
    monotonic: float | None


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


def elapsed(last: Moment | None, now: Moment) -> float | None:
    """Return the seconds between two readings, or None if not certain.

    After a reboot, or after too long without a reading, nobody knows
    what happened in between.
    """
    if last is None or last.boot is None or last.boot != now.boot:
        return None
    seconds = now.monotonic - last.monotonic
    return seconds if 0 < seconds <= ups_history.GAP_SECONDS else None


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


def new_readings(samples: sqlite3.Connection,
                 last: Moment | None) -> list[tuple[Moment, dict]]:
    """Return the saved readings that are not in the log yet, oldest first.

    If even the newest one is older than the last one in the log, the
    history was started again after a wrong clock, so all of it is new.
    """
    rows = [row for row in ups_history.history_rows(samples, ups_history.KEEP)
            if row[2]]
    if last and rows and rows[0][0] >= last.stamp:
        rows = [row for row in rows if row[0] > last.stamp]
    return [(Moment(row[0], row[4], row[5]), json.loads(row[2]))
            for row in reversed(rows)]


def add(db: sqlite3.Connection, last: Moment | None, now: Moment,
        reading: dict) -> None:
    """Start, continue or end a power cut with one reading."""
    current = db.execute("SELECT started, lowest_charge FROM outages "
                         "WHERE ended IS NULL").fetchone()
    lasts = on_battery(current is not None, reading)
    if current is None and not lasts:
        return
    seconds = elapsed(last, now)
    charge = reading["charge_percent"] if lasts else None
    if current is None:
        db.execute("INSERT INTO outages VALUES (?, NULL, 0, ?, ?)",
                   (now.stamp, seconds is not None, charge))
        return
    known = [value for value in (current[1], charge) if value is not None]
    db.execute("UPDATE outages SET ended = ?, seconds = seconds + ?, "
               "exact = exact AND ?, lowest_charge = ? WHERE started = ?",
               (None if lasts else now.stamp, seconds or 0,
                seconds is not None, min(known, default=None), current[0]))


def update(folder: Path, name: str, samples: sqlite3.Connection) -> None:
    """Bring the log of one UPS up to date with its saved readings.

    samples is the open history. Everything happens in one transaction
    that also notes the newest reading, so repeating it changes nothing
    and an interrupted run is made up for by the next one.
    """
    with closing(connect(folder / FOLDER / f"{name}.db", True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT since, stamp, boot, monotonic "
                         "FROM progress").fetchone()
        last = Moment(*row[1:]) if row else None
        readings = new_readings(samples, last)
        if not readings:
            return
        since = row[0] if row else readings[0][0].stamp
        for now, reading in readings:
            add(db, last, now, reading)
            last = now
        db.execute("DELETE FROM progress")
        db.execute("INSERT INTO progress VALUES (?, ?, ?, ?)", (since, *last))
        db.execute("DELETE FROM outages WHERE started IN (SELECT started "
                   "FROM outages ORDER BY started DESC LIMIT -1 OFFSET ?)",
                   (KEEP,))


def totals(rows: list[dict], now: datetime, days: int) -> dict:
    """Count the power cuts that started in the last days."""
    first = ups_history.utc_text(now - timedelta(days=days))
    recent = [row for row in rows if row["started"] >= first]
    return {"days": days, "count": len(recent),
            "seconds": round(sum(row["seconds"] for row in recent), 3),
            "longest_seconds": max((row["seconds"] for row in recent),
                                   default=0),
            "exact": all(row["exact"] for row in recent)}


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
                "SELECT started, ended, seconds, exact, lowest_charge "
                "FROM outages WHERE started >= ? ORDER BY started DESC",
                (first,)).fetchall()
    except FileNotFoundError:
        pass
    rows = [{"started": started, "ended": ended,
             "seconds": round(seconds, 3), "exact": bool(exact),
             "lowest_charge_percent": charge}
            for started, ended, seconds, exact, charge in found]
    return {"schema": SCHEMA, "device": name, "since": since,
            "reported_at": now.isoformat(), "outages": rows[:WINDOW],
            "totals": [totals(rows, now, days) for days in PERIODS]}
