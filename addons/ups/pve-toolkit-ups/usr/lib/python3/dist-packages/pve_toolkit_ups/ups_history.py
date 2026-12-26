"""Record one UPS observation or read recent history from a private file."""

import argparse
import fcntl
import json
import os
import sqlite3
import subprocess
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from . import ups_database, ups_timeline
from . import ups_observation as ups
from .ups_report import render

# Readings on battery come every few seconds. Older ones are thinned out
# until about one a minute is left, see thin().
THIN_SECONDS = 60
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
DRIVER_ERRORS = {"driver_starting", "driver_stale", "driver_disconnected"}


class ClockBehind(ValueError):
    """The system clock is not later than the newest saved sample.

    kind says what the saved boot and steady clock data show:
    "clock_set_back" (same boot, the steady clock went on, so the wall
    clock was moved back), "after_reboot" (a new boot whose clock is
    behind), or "unknown" (no such data for the newest sample). Saved
    samples are never changed or removed. Recording starts again once
    the clock passes the newest saved sample.
    """

    def __init__(self, kind: str) -> None:
        """Keep the kind as a stable code for reports."""
        self.kind = kind
        super().__init__(f"clock is not later than the newest sample "
                         f"({kind})")


class OwnerUnconfirmed(Exception):
    """An earlier owner check was interrupted before its result was saved.

    That check may have seen a different UPS, so nothing is recorded
    until "enroll --ups NAME --resume" confirms the owner again.
    """


def boot_id() -> str | None:
    """Return the random id Linux gives the current boot, if readable."""
    try:
        value = BOOT_ID.read_text().strip()
    except OSError:
        return None
    if len(value) != 36 or value.count("-") != 4:
        return None
    return value


def acquisition() -> tuple[str, float] | None:
    """Return the current boot id and steady clock, or None."""
    boot = boot_id()
    return (boot, time.monotonic()) if boot else None


def utc_text(stamp: datetime) -> str:
    """Write a time the one way all stored samples use."""
    if stamp.utcoffset() is None:
        raise ValueError("observation time requires a time zone")
    return stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")


def clock_kind(db: sqlite3.Connection, stamp: str,
               acquired: tuple[str, float] | None) -> str:
    """Tell why the clock is behind the newest sample, if data allows."""
    if not acquired:
        return "unknown"
    last = db.execute("SELECT boot, monotonic FROM acquisitions "
                      "WHERE stamp = ?", (stamp,)).fetchone()
    if not last:
        return "unknown"
    if last[0] != acquired[0]:
        return "after_reboot"
    return "clock_set_back" if acquired[1] > last[1] else "unknown"


def insert(db: sqlite3.Connection, source: str, stamp: datetime,
           reading: dict | None, reason: str | None,
           acquired: tuple[str, float] | None) -> None:
    """Add one sample inside the caller's open transaction."""
    instant = utc_text(stamp)
    if db.execute("PRAGMA user_version").fetchone()[0] != ups_database.VERSION:
        acquired = None  # format 0 has no place for boot data
    last = db.execute("SELECT stamp, source FROM samples "
                      "ORDER BY stamp DESC LIMIT 1").fetchone()
    if last and last[1] != source:
        raise ValueError("history belongs to a different UPS")
    if last and instant <= last[0]:
        raise ClockBehind(clock_kind(db, last[0], acquired))
    data = json.dumps(reading, allow_nan=False) if reading else None
    db.execute("INSERT INTO samples VALUES (?, ?, ?)", (instant, source, data))
    if acquired:
        db.execute("INSERT INTO acquisitions VALUES (?, ?, ?)",
                   (instant, *acquired))
    if reason:
        if reading is not None or reason not in DRIVER_ERRORS:
            raise ValueError("invalid driver failure")
        db.execute(ups_database.ERRORS_SQL.replace(
            "CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1))
        db.execute("INSERT INTO driver_errors VALUES (?, ?)",
                   (instant, reason))
    db.execute("DELETE FROM samples WHERE stamp IN "
               "(SELECT stamp FROM samples ORDER BY stamp DESC "
               "LIMIT -1 OFFSET ?)", (ups_database.KEEP,))


def append(db: sqlite3.Connection, source: str, stamp: datetime,
           reading: dict | None, reason: str | None = None,
           acquired: tuple[str, float] | None = None,
           finish: bool = False) -> None:
    """Keep a single chronological stream and trim it in one transaction.

    acquired is the boot id and steady clock of the reading, if known.
    finish also closes the open owner check in the same transaction.
    """
    ups_database.limit_time(db, ups_database.QUERY_SECONDS)
    with db:
        db.execute("BEGIN IMMEDIATE")
        insert(db, source, stamp, reading, reason, acquired)
        if finish:
            db.execute("UPDATE enrollment SET pending = NULL")


def thin(db: sqlite3.Connection) -> None:
    """Drop the second newest sample if its neighbours tell the same.

    The collector calls this while the UPS runs on battery and is read
    every few seconds. The newest sample always stays, so the current
    values are fresh, while older ones end up about a minute apart. So a
    long time on battery does not push the rest of the history out. A
    sample with a change of mode or flags is never dropped.
    """
    rows = ups_database.history_rows(db, 3)
    if len(rows) < 3 or not all(row[2] for row in rows):
        return
    states = [(reading["mode"], reading["flags"])
              for reading in (json.loads(row[2]) for row in rows)]
    newest, oldest = (datetime.fromisoformat(rows[i][0]) for i in (0, 2))
    if (states[0] != states[1] or states[1] != states[2]
            or (newest - oldest).total_seconds() > THIN_SECONDS):
        return
    ups_database.limit_time(db, ups_database.QUERY_SECONDS)
    with db:
        db.execute("DELETE FROM samples WHERE stamp = ?", (rows[1][0],))


def enroll(db: sqlite3.Connection, device: str, fingerprint: str,
           stamp: datetime, reading: dict,
           acquired: tuple[str, float] | None) -> None:
    """Record who a history belongs to together with its first reading.

    Both are saved in one transaction, so a history is never left
    enrolled without a sample, or with a sample and no owner.
    """
    ups_database.limit_time(db, ups_database.QUERY_SECONDS)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM enrollment").fetchone():
            raise ValueError("UPS history is already enrolled")
        db.execute("INSERT INTO enrollment VALUES (?, ?, ?, NULL, NULL)",
                   (device, fingerprint, utc_text(stamp)))
        insert(db, f"nut:{device}", stamp, reading, None, acquired)


def set_owner_state(db: sqlite3.Connection, column: str,
                    stamp: datetime | None) -> None:
    """Commit one owner state change: start, close or block a check.

    Blocking also closes the open check in the same transaction.
    """
    ups_database.limit_time(db, ups_database.QUERY_SECONDS)
    value = utc_text(stamp) if stamp else None
    with db:
        db.execute("BEGIN IMMEDIATE")
        if column == "blocked":
            db.execute("UPDATE enrollment SET blocked = ?, pending = NULL "
                       "WHERE blocked IS NULL", (value,))
        elif column == "pending":
            db.execute("UPDATE enrollment SET pending = ?", (value,))
        else:
            raise ValueError("unknown owner state")


def block(db: sqlite3.Connection, stamp: datetime) -> None:
    """Mark an enrolled history as taken over by a different UPS."""
    set_owner_state(db, "blocked", stamp)


def owner_findings(db: sqlite3.Connection) -> list[str]:
    """Describe the owner of a history for the report.

    "identity_unverified" means the UPS reported no serial number at
    enrollment. "device_changed" means a different UPS was seen and the
    history is no longer written. "owner_unconfirmed" means a check was
    interrupted and must be confirmed with enroll --resume. Format 0
    histories have no owner.
    """
    if db.execute("PRAGMA user_version").fetchone()[0] != ups_database.VERSION:
        return ["owner_unknown"]
    row = db.execute("SELECT fingerprint, blocked, pending FROM enrollment "
                     "LIMIT 1").fetchone()
    if row is None:
        return ["owner_unknown"]
    findings = []
    if row[0].startswith("unverified:"):
        findings.append("identity_unverified")
    if row[1] is not None:
        findings.append("device_changed")
    elif row[2] is not None:
        findings.append("owner_unconfirmed")
    return findings


def pending_finding(path: Path, busy: float = 2.0) -> str:
    """Tell a running owner check from one that was left unfinished.

    The collector marks a check as open before it asks NUT and closes
    it in the write that saves the answer, so a reader can see an open
    check while it runs. "owner_check_running" means a writer holds
    the history lock now, or the check closed while this was asked.
    "owner_unconfirmed" means the check is still open while no writer
    runs: it was interrupted and needs enroll --resume. The shared lock
    is held only for one short read, and only in this case.
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return "owner_check_running"
        if not os.path.samestat(os.fstat(fd), path.lstat()):
            raise ValueError("UPS history changed")
        with closing(ups_database.connect(path, False, busy=busy)) as db:
            still_open = "owner_unconfirmed" in owner_findings(db)
        return "owner_unconfirmed" if still_open else "owner_check_running"
    finally:
        os.close(fd)


def arguments() -> argparse.Namespace:
    """Require an explicit source or an offline history request."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("database", type=Path, help="One file per UPS")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ups", help="Record one local NUT observation")
    group.add_argument("--simulate", choices=ups.SCENARIOS,
                       help="Append one synthetic reading")
    group.add_argument("--show", action="store_true", help="Read JSON history")
    group.add_argument("--html", action="store_true", help="Read HTML history")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the plan without opening a database")
    return parser.parse_args()


def record(db: sqlite3.Connection, args: argparse.Namespace,
           expected: str | None = None) -> dict | None:
    """Record failures explicitly so old values cannot appear current.

    Returns the saved reading, or None if the UPS could not be read.

    expected is the enrolled fingerprint. When it is given, a reading
    from a different UPS raises DeviceChanged and nothing is saved, and
    saving a sample also closes the open owner check.
    """
    source = "simulator" if args.simulate else f"nut:{args.ups}"
    existing = db.execute("SELECT source FROM samples LIMIT 1").fetchone()
    if existing and existing[0] != source:
        raise ValueError("history belongs to a different UPS")
    reading = reason = None
    try:
        raw = (ups.simulate(args.simulate) if args.simulate
               else ups.query(args.ups))
        reading = (ups.snapshot(raw) if expected is None
                   else ups.enrolled_snapshot(raw, expected))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, ups.DriverUnavailable):
            reason = exc.reason
        logger.error("UPS unavailable ({})", ups.failure_reason(exc))
    append(db, source, datetime.now(timezone.utc), reading, reason,
           acquisition(), finish=expected is not None)
    return reading


def write(args: argparse.Namespace) -> tuple[bool, list[dict]]:
    """Add one sample under the write lock and return the newest rows."""
    with ups_database.locked(args.database, create=True):
        ups_database.require_current(args.database)
        with closing(ups_database.connect(args.database, True)) as db:
            # Enrolled histories are written only by the collector,
            # which checks that the reading comes from the owner.
            if db.execute("SELECT 1 FROM enrollment").fetchone():
                raise ValueError("enrolled UPS history is written by the "
                                 "collector only")
            reading = record(db, args)
            return reading is not None, ups_timeline.timeline(db, 2)


def main() -> int:
    """Read offline or append exactly one sample per invocation."""
    args = arguments()
    writing = not (args.show or args.html)
    try:
        cmd = ups.command(args.ups) if args.ups is not None else None
        if args.dry_run:
            print(json.dumps({"write": writing, "command": cmd,
                              "database": str(args.database)}))
            return 0
        if writing:
            success, rows = write(args)
        else:
            success = True
            with closing(ups_database.connect(args.database, False)) as db:
                rows = ups_timeline.timeline(db, ups_database.KEEP)
        result = ups_timeline.report(rows[-1:] if writing else rows,
                                     datetime.now(timezone.utc))
        print(render(result) if args.html else json.dumps(result))
        return 0 if success else 1
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        logger.error("History operation failed ({})", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
