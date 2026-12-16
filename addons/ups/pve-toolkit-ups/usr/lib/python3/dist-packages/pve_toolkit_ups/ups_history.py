"""Record one UPS observation or read recent history from a private file."""

import argparse
import json
import os
import sqlite3
import stat
import subprocess
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger

from . import ups_observation as ups
from .ups_report import render

KEEP = 1440
GAP_SECONDS = 180
APP_ID = 0x55505331
# Largest history file and largest journal file that are opened. A full
# history of KEEP samples needs well under 2 MiB.
MAX_FILE_BYTES = 8 * 1024 * 1024
# Largest rollback journal. Besides a copy of each changed page, SQLite
# stores 8 bytes per page (page number and checksum) and a header for
# each sector. This allows that overhead for the smallest page size.
MAX_JOURNAL_BYTES = MAX_FILE_BYTES + MAX_FILE_BYTES // 64 + 65536
# Longest time one database operation may run before it is stopped.
QUERY_SECONDS = 2.0
# The only tables a history may contain, with their exact definitions.
SAMPLES_SQL = ("CREATE TABLE samples (stamp TEXT PRIMARY KEY, "
               "source TEXT NOT NULL, reading TEXT)")
ERRORS_SQL = ("CREATE TABLE driver_errors ("
              "stamp TEXT PRIMARY KEY REFERENCES samples(stamp) "
              "ON DELETE CASCADE, reason TEXT NOT NULL)")
# The two allowed schemas, as rows of (type, name, table, sql). The
# indexes are made by SQLite itself for the primary keys and have no SQL.
# The driver_errors table is created when the first driver error is saved.
SAMPLES_ROWS = {
    ("table", "samples", "samples", SAMPLES_SQL),
    ("index", "sqlite_autoindex_samples_1", "samples", None),
}
ERRORS_ROWS = {
    ("table", "driver_errors", "driver_errors", ERRORS_SQL),
    ("index", "sqlite_autoindex_driver_errors_1", "driver_errors", None),
}
SCHEMAS = (SAMPLES_ROWS, SAMPLES_ROWS | ERRORS_ROWS)
# Start of a valid SQLite file. Bytes 18 and 19 hold the journal format:
# 1 is the classic rollback journal, 2 is WAL, which is never used here.
HEADER = b"SQLite format 3\x00"
DRIVER_ERRORS = {"driver_starting", "driver_stale", "driver_disconnected"}
EVENT_FLAGS = {
    "LB": "low_battery",
    "CAL": "calibration",
    "OVER": "overload",
    "RB": "replace_battery",
    "ALARM": "alarm",
    "FSD": "forced_shutdown",
}


class ClockBehind(ValueError):
    """The system clock is not later than the newest saved sample.

    This happens after the clock was set back, for example by a time
    server correction or a wrong hardware clock at boot. Saved samples
    are never changed or removed. Recording starts again once the
    clock passes the newest saved sample.
    """


def check_sidecar(path: Path) -> None:
    """Allow only a small, private rollback journal next to a history.

    WAL files (-wal, -shm) are never used by the toolkit, so finding one
    means another program changed the file. A journal that breaks these
    rules is left in place untouched, so it can still be examined.
    """
    for suffix in ("-wal", "-shm"):
        if os.path.lexists(path.with_name(path.name + suffix)):
            raise ValueError("unexpected UPS history WAL file")
    journal = path.with_name(path.name + "-journal")
    try:
        info = journal.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) & 0o077
            or info.st_size > MAX_JOURNAL_BYTES):
        raise ValueError("unexpected UPS history journal")


def check_file(path: Path) -> os.stat_result:
    """Check size and journal format of a history before SQLite opens it.

    An empty file is allowed: it is a history that is about to be created.
    Returns the identity of the checked file, so the caller can make
    sure SQLite opened the same file.
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("history must be a regular file")
        if info.st_size > MAX_FILE_BYTES:
            raise ValueError("UPS history file too large")
        header = stream.read(20)
    if header and (header[:16] != HEADER or header[18:20] != b"\x01\x01"):
        raise ValueError("unrecognized history database")
    check_sidecar(path)
    return info


def limit_time(db: sqlite3.Connection, seconds: float) -> None:
    """Stop any single database operation that runs longer than seconds.

    SQLite calls the handler every 1000 steps. A true result aborts the
    running statement with sqlite3.OperationalError.
    """
    end = time.monotonic() + seconds
    db.set_progress_handler(lambda: time.monotonic() > end, 1000)


def check_schema(db: sqlite3.Connection) -> None:
    """Accept only one of the exact history schemas and a bounded size."""
    rows = db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master "
                      "LIMIT 5").fetchall()
    if set(rows) not in SCHEMAS or len(rows) != len(set(rows)):
        raise ValueError("unexpected UPS history schema")
    pages = db.execute("PRAGMA page_count").fetchone()[0]
    size = db.execute("PRAGMA page_size").fetchone()[0]
    if pages * size > MAX_FILE_BYTES:
        raise ValueError("UPS history file too large")
    if db.execute("PRAGMA user_version").fetchone()[0] != 0:
        raise ValueError("unsupported UPS history version")
    if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise ValueError("unexpected UPS history journal mode")


def prepare(db: sqlite3.Connection, path: Path, writable: bool,
            create: bool) -> None:
    """Check an opened file, or turn a new empty file into a history."""
    # No stored text may be longer than this, schema entries included.
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8192)
    db.execute("PRAGMA trusted_schema = OFF")
    db.execute("PRAGMA foreign_keys = ON")
    limit_time(db, QUERY_SECONDS)
    identity = db.execute("PRAGMA application_id").fetchone()[0]
    if identity != APP_ID:
        if not writable or not create or path.stat().st_size:
            raise ValueError("unrecognized history database")
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(SAMPLES_SQL)
            db.execute(f"PRAGMA application_id = {APP_ID}")
    check_schema(db)
    if writable:
        # Writes that would grow the file past the limit fail instead.
        size = db.execute("PRAGMA page_size").fetchone()[0]
        db.execute(f"PRAGMA max_page_count = {MAX_FILE_BYTES // size}")


def connect(path: Path, writable: bool, *, create: bool = True,
            busy: float = 2.0) -> sqlite3.Connection:
    """Open a private history file, refusing unrelated databases.

    busy is how many seconds to wait while another process holds a lock.
    Opening, append() and timeline() each get QUERY_SECONDS of
    database work. Waiting for a lock is limited by busy instead.
    """
    if path.is_symlink():
        raise ValueError("refusing a symbolic link")
    if writable and create and not path.exists():
        path.touch(mode=0o600, exist_ok=False)
    if not path.is_file():
        raise ValueError("history must be a regular file")
    checked = check_file(path)
    mode = "rw" if writable else "ro"
    uri = f"{path.absolute().as_uri()}?mode={mode}"
    db = sqlite3.connect(uri, uri=True, timeout=busy)
    try:
        prepare(db, path, writable, create)
        # The file must not have been replaced while it was opened.
        if not os.path.samestat(checked, path.lstat()):
            raise ValueError("UPS history changed while opening")
        return db
    except Exception:
        db.close()
        raise


def append(db: sqlite3.Connection, source: str, stamp: datetime,
           reading: dict | None, reason: str | None = None) -> None:
    """Keep a single chronological stream and trim it in one transaction."""
    if stamp.utcoffset() is None:
        raise ValueError("observation time requires a time zone")
    instant = stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
    data = json.dumps(reading, allow_nan=False) if reading else None
    limit_time(db, QUERY_SECONDS)
    with db:
        db.execute("BEGIN IMMEDIATE")
        last = db.execute("SELECT stamp, source FROM samples "
                          "ORDER BY stamp DESC LIMIT 1").fetchone()
        if last and last[1] != source:
            raise ValueError("history belongs to a different UPS")
        if last and instant <= last[0]:
            raise ClockBehind("clock is not later than the newest sample")
        db.execute("INSERT INTO samples VALUES (?, ?, ?)",
                   (instant, source, data))
        if reason:
            if reading is not None or reason not in DRIVER_ERRORS:
                raise ValueError("invalid driver failure")
            db.execute(ERRORS_SQL.replace("CREATE TABLE",
                                          "CREATE TABLE IF NOT EXISTS", 1))
            db.execute("INSERT INTO driver_errors VALUES (?, ?)",
                       (instant, reason))
        db.execute("DELETE FROM samples WHERE stamp IN "
                   "(SELECT stamp FROM samples ORDER BY stamp DESC "
                   "LIMIT -1 OFFSET ?)", (KEEP,))


def changes(previous: dict | None, current: dict) -> list[str]:
    """Compare consecutive readings without guessing mains availability."""
    events = []
    if previous and previous["mode"] != current["mode"]:
        events.append("mode_" + current["mode"])
    for flag, label in EVENT_FLAGS.items():
        active = flag in current["flags"]
        before = bool(previous and flag in previous["flags"])
        if active != before:
            events.append(label + ("_active" if active else "_cleared"))
    return events


def history_rows(db: sqlite3.Connection, limit: int) -> list[tuple]:
    """Read one consistent window, including databases predating errors."""
    has_errors = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='driver_errors'"
    ).fetchone()
    if has_errors:
        query = ("SELECT stamp, source, reading, reason FROM samples "
                 "LEFT JOIN driver_errors USING(stamp) ")
    else:
        query = "SELECT stamp, source, reading, NULL FROM samples "
    cursor = db.execute(query + "ORDER BY stamp DESC LIMIT ?", (limit,))
    return cursor.fetchall()


def timeline(db: sqlite3.Connection, limit: int = KEEP) -> list[dict]:
    """Break comparisons across missing data and long polling intervals."""
    if not 1 <= limit <= KEEP:
        raise ValueError("invalid history length")
    limit_time(db, QUERY_SECONDS)
    rows = history_rows(db, limit)
    result = []
    previous = last = None
    for stamp, source, data, reason in reversed(rows):
        now = datetime.fromisoformat(stamp)
        reading = json.loads(data) if data else None
        # Older collectors could store a startup status as a reading.
        if reading and "WAIT" in reading["flags"]:
            reading, reason = None, "driver_starting"
        elif reading and "STALE" in reading["flags"]:
            reading, reason = None, "driver_stale"
        events = []
        if last and (now - last).total_seconds() > GAP_SECONDS:
            events.append("sampling_gap")
            previous = None
        if reading is None:
            if not last or previous or events:
                events.append("unavailable")
            if reason and (not result or result[-1]["error"] != reason):
                events.append(reason)
        else:
            if last and result[-1]["snapshot"] is None:
                events.append("communication_restored")
            events.extend(changes(previous, reading))
        result.append({"time": stamp, "source": source,
                       "snapshot": reading, "events": events,
                       "error": reason})
        previous, last = reading, now
    return result


def diagnostics(rows: list[dict], recent: bool) -> dict:
    """Summarize reported warnings without granting maintenance permission."""
    findings = []
    current = rows[-1]["snapshot"] if rows else None
    if current is None:
        findings.append("unavailable")
        if rows and rows[-1].get("error"):
            findings.append(rows[-1]["error"])
    else:
        if not recent:
            findings.append("stale_or_future_sample")
        if current["mode"] != "online":
            findings.append("mode_" + current["mode"])
        for flag, label in EVENT_FLAGS.items():
            if flag in current["flags"]:
                findings.append(label)
        if "CHRG" in current["flags"]:
            findings.append("charging")
        if "DISCHRG" in current["flags"]:
            findings.append("discharging")
        for field in ("charge_percent", "runtime_seconds", "load_percent"):
            if current.get(field) is None:
                findings.append("missing_" + field)
        if (current.get("load_percent") or 0) > 100:
            findings.append("load_above_100_percent")
    return {"findings": findings, "maintenance_allowed": False,
            "shutdown_allowed": False}


def battery_summary(rows: list[dict]) -> dict:
    """Describe battery readings in this window without inferring outages.

    A single observation identifies a period but cannot establish its
    duration. Only add time between consecutive battery readings from
    the same stream. Never extend the final reading to the report time.
    """
    periods = samples = 0
    minimum = previous = None
    elapsed = timedelta()
    for row in rows:
        reading = row["snapshot"]
        if (not reading or reading["mode"] != "battery"
                or "CAL" in reading["flags"]):
            previous = None
            continue
        stamp = datetime.fromisoformat(row["time"])
        if previous is None or row["source"] != previous[0]:
            periods += 1
        else:
            interval = stamp - previous[1]
            if 0 < interval.total_seconds() <= GAP_SECONDS:
                elapsed += interval
            else:
                periods += 1
        samples += 1
        previous = (row["source"], stamp)
        charge = reading.get("charge_percent")
        if charge is not None and (minimum is None or charge < minimum):
            minimum = charge
    return {"periods": periods, "samples": samples,
            "observed_seconds": elapsed.total_seconds() or None,
            "minimum_charge_percent": minimum}


def report(rows: list[dict], now: datetime) -> dict:
    """Mark missing, old and future observations as unusable."""
    fresh = False
    if rows and rows[-1]["snapshot"] is not None:
        age = now - datetime.fromisoformat(rows[-1]["time"])
        fresh = 0 <= age.total_seconds() <= GAP_SECONDS
    return {"schema": "ups-history-v1", "recent_sample": fresh,
            "reported_at": now.isoformat(), "samples": rows,
            "driver_freshness_verified": False,
            "battery_summary": battery_summary(rows),
            "diagnostics": diagnostics(rows, fresh)}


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


def record(db: sqlite3.Connection, args: argparse.Namespace) -> bool:
    """Record failures explicitly so old values cannot appear current."""
    source = "simulator" if args.simulate else f"nut:{args.ups}"
    existing = db.execute("SELECT source FROM samples LIMIT 1").fetchone()
    if existing and existing[0] != source:
        raise ValueError("history belongs to a different UPS")
    reading = reason = None
    try:
        raw = (ups.simulate(args.simulate) if args.simulate
               else ups.query(args.ups))
        reading = ups.snapshot(raw)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, ups.DriverUnavailable):
            reason = exc.reason
        logger.error("UPS unavailable ({})", ups.failure_reason(exc))
    append(db, source, datetime.now(timezone.utc), reading, reason)
    return reading is not None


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
        with closing(connect(args.database, writing)) as db:
            success = not writing or record(db, args)
            rows = timeline(db, 2 if writing else KEEP)
        now = datetime.now(timezone.utc)
        result = report(rows[-1:] if writing else rows, now)
        if args.html:
            print(render(result))
        else:
            print(json.dumps(result))
        return 0 if success else 1
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        logger.error("History operation failed ({})", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
