"""Shared parts of the small databases that are kept next to a history.

The history of a UPS covers about a day. The log of power cuts and the
long-term values are made from it and kept much longer, each in a private
file of its own. Both take over new readings in the same way.
"""

import json
import sqlite3
import stat
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Protocol

from . import ups_database, ups_timeline


class Moment(Protocol):
    """Anything that has the two clocks of a saved reading."""

    stamp: str
    boot: str | None
    monotonic: float | None


class Sample(NamedTuple):
    """One saved reading, or a missing one, with its two clocks."""

    stamp: str
    reading: dict | None
    boot: str | None
    monotonic: float | None


class Format(NamedTuple):
    """What tells the files of one kind from all others."""

    app_id: int
    version: int
    tables: tuple[str, ...]


def saved_samples(samples: sqlite3.Connection) -> list[Sample]:
    """Return the whole saved history, oldest first."""
    return [Sample(row[0], json.loads(row[2]) if row[2] else None, *row[4:])
            for row in reversed(ups_database.history_rows(
                samples, ups_database.KEEP))]


def seconds_between(before: Moment, now: Moment) -> float:
    """Return the time between two samples in a row, or 0 if not certain.

    It is certain if both are from the same boot, at most GAP_SECONDS
    apart, and the wall clock was not moved in between.
    """
    if not before.stamp:
        return 0
    clocks = (before.boot, before.monotonic), (now.boot, now.monotonic)
    wall = datetime.fromisoformat(now.stamp) - datetime.fromisoformat(
        before.stamp)
    events = ups_timeline.clock_events(*clocks, wall.total_seconds(), True)
    seconds = ups_timeline.steady_seconds(*clocks, events)
    if seconds is None or seconds > ups_timeline.GAP_SECONDS:
        return 0
    return seconds


def check(db: sqlite3.Connection, kind: Format) -> None:
    """Accept only a file with the exact format of this version."""
    found = {sql for sql, in db.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL LIMIT 8")}
    if (db.execute("PRAGMA application_id").fetchone()[0] != kind.app_id
            or db.execute("PRAGMA user_version").fetchone()[0] != kind.version
            or found != set(kind.tables)):
        raise ValueError("unrecognized UPS database")


def connect(path: Path, kind: Format, writable: bool) -> sqlite3.Connection:
    """Open the private file of one UPS. A writer creates a missing one."""
    if writable:
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.touch(mode=0o600)
    ups_database.private(path.parent, stat.S_IFDIR, 0o700)
    ups_database.private(path, stat.S_IFREG, 0o600)
    ups_database.check_file(path)
    uri = f"{path.absolute().as_uri()}?mode={'rw' if writable else 'ro'}"
    db = sqlite3.connect(uri, uri=True, timeout=2.0)
    try:
        db.execute("PRAGMA trusted_schema = OFF")
        ups_database.limit_time(db, ups_database.QUERY_SECONDS)
        if writable and not path.stat().st_size:
            with db:
                db.execute("BEGIN IMMEDIATE")
                for table in kind.tables:
                    db.execute(table)
                db.execute(f"PRAGMA application_id = {kind.app_id}")
                db.execute(f"PRAGMA user_version = {kind.version}")
        check(db, kind)
        return db
    except Exception:
        db.close()
        raise


def enrollment(samples: sqlite3.Connection) -> str:
    """Return when the UPS of an open history was enrolled."""
    return samples.execute("SELECT enrolled FROM enrollment").fetchone()[0]
