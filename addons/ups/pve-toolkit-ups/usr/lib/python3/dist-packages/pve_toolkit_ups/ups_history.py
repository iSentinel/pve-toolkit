"""Record one UPS observation or read recent history from a private file."""

import argparse
import fcntl
import json
import os
import sqlite3
import stat
import subprocess
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from . import ups_observation as ups
from .ups_report import BREAKS, render

KEEP = 1440
GAP_SECONDS = 180
# Readings on battery come every few seconds. Older ones are thinned out
# until about one a minute is left, see thin().
THIN_SECONDS = 60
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
# Format 1 adds who the history belongs to and, for every sample, which
# boot it was taken in and the steady clock at that moment.
# "blocked" holds the time a different UPS was first seen under this
# name. From then on the history is never written again. "pending" is
# set before each NUT query and cleared in the same write that saves
# its result, so a crash in between is noticed at the next start.
ENROLLMENT_SQL = ("CREATE TABLE enrollment (device TEXT NOT NULL, "
                  "fingerprint TEXT NOT NULL, enrolled TEXT NOT NULL, "
                  "blocked TEXT, pending TEXT)")
ACQUISITIONS_SQL = ("CREATE TABLE acquisitions ("
                    "stamp TEXT PRIMARY KEY REFERENCES samples(stamp) "
                    "ON DELETE CASCADE, boot TEXT NOT NULL, "
                    "monotonic REAL NOT NULL)")
VERSION = 1
# The allowed schemas for each format number, as rows of (type, name,
# table, sql). The indexes are made by SQLite itself for the primary
# keys and have no SQL. driver_errors is created with the first error.
SAMPLES_ROWS = {
    ("table", "samples", "samples", SAMPLES_SQL),
    ("index", "sqlite_autoindex_samples_1", "samples", None),
}
ERRORS_ROWS = {
    ("table", "driver_errors", "driver_errors", ERRORS_SQL),
    ("index", "sqlite_autoindex_driver_errors_1", "driver_errors", None),
}
FORMAT_ROWS = SAMPLES_ROWS | {
    ("table", "enrollment", "enrollment", ENROLLMENT_SQL),
    ("table", "acquisitions", "acquisitions", ACQUISITIONS_SQL),
    ("index", "sqlite_autoindex_acquisitions_1", "acquisitions", None),
}
SCHEMAS = {
    0: (SAMPLES_ROWS, SAMPLES_ROWS | ERRORS_ROWS),
    VERSION: (FORMAT_ROWS, FORMAT_ROWS | ERRORS_ROWS),
}
# Within one boot, wall time and the steady clock may drift apart by
# this many seconds between two samples before it counts as a jump.
CLOCK_TOLERANCE = 30
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
# Start of a valid SQLite file. Bytes 18 and 19 hold the journal format:
# 1 is the classic rollback journal, 2 is WAL, which is never used here.
HEADER = b"SQLite format 3\x00"
DRIVER_ERRORS = {"driver_starting", "driver_stale", "driver_disconnected"}
# Owner findings under which the newest reading is not shown as current.
# The saved samples stay readable as history.
WITHHELD = ("device_changed", "owner_unconfirmed", "owner_check_running")
# The owner state each finding leads to, strongest first. A history
# whose findings match none of them has a confirmed owner: it is
# enrolled with a serial number, not blocked and has no open check.
OWNER_STATES = (
    ("device_changed", "changed"),
    ("owner_unconfirmed", "unconfirmed"),
    ("owner_check_running", "check_running"),
    ("owner_unknown", "unknown"),
    ("identity_unverified", "unverified"),
)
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


def private(path: Path, kind: int, mode: int) -> None:
    """Require private files belonging to the local execution account."""
    info = path.lstat()
    if (stat.S_IFMT(info.st_mode) != kind or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != mode):
        raise PermissionError("unsafe UPS history permissions")
    if kind == stat.S_IFREG and info.st_nlink != 1:
        raise PermissionError("unexpected UPS history link")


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


def file_version(path: Path) -> int | None:
    """Read the format number from the file header, without SQLite.

    Writers call this before opening, so SQLite never touches (or
    recovers a journal of) a history they would refuse. None means an
    empty file that is about to become a new history.
    """
    with path.open("rb") as stream:
        header = stream.read(64)
    if not header:
        return None
    if len(header) < 64:
        raise ValueError("unrecognized history database")
    return int.from_bytes(header[60:64], "big")


def require_current(path: Path) -> None:
    """Refuse to write a history in an older format."""
    if file_version(path) not in (None, VERSION):
        raise ValueError("older UPS history is kept read-only")


def limit_time(db: sqlite3.Connection, seconds: float) -> None:
    """Stop any single database operation that runs longer than seconds.

    SQLite calls the handler every 1000 steps. A true result aborts the
    running statement with sqlite3.OperationalError.
    """
    end = time.monotonic() + seconds
    db.set_progress_handler(lambda: time.monotonic() > end, 1000)


def check_schema(db: sqlite3.Connection) -> None:
    """Accept only one of the exact history schemas and a bounded size."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in SCHEMAS:
        raise ValueError("unsupported UPS history version")
    rows = db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master "
                      "LIMIT 8").fetchall()
    if set(rows) not in SCHEMAS[version] or len(rows) != len(set(rows)):
        raise ValueError("unexpected UPS history schema")
    pages = db.execute("PRAGMA page_count").fetchone()[0]
    size = db.execute("PRAGMA page_size").fetchone()[0]
    if pages * size > MAX_FILE_BYTES:
        raise ValueError("UPS history file too large")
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
            add_format_tables(db)
            db.execute(f"PRAGMA application_id = {APP_ID}")
    check_schema(db)
    if writable:
        # Writes that would grow the file past the limit fail instead.
        size = db.execute("PRAGMA page_size").fetchone()[0]
        db.execute(f"PRAGMA max_page_count = {MAX_FILE_BYTES // size}")


def add_format_tables(db: sqlite3.Connection) -> None:
    """Add the tables of the current format to a new history.

    Histories in format 0 are never upgraded: they stay read-only.
    """
    db.execute(ENROLLMENT_SQL)
    db.execute(ACQUISITIONS_SQL)
    db.execute(f"PRAGMA user_version = {VERSION}")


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
    if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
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
        db.execute(ERRORS_SQL.replace("CREATE TABLE",
                                      "CREATE TABLE IF NOT EXISTS", 1))
        db.execute("INSERT INTO driver_errors VALUES (?, ?)",
                   (instant, reason))
    db.execute("DELETE FROM samples WHERE stamp IN "
               "(SELECT stamp FROM samples ORDER BY stamp DESC "
               "LIMIT -1 OFFSET ?)", (KEEP,))


def append(db: sqlite3.Connection, source: str, stamp: datetime,
           reading: dict | None, reason: str | None = None,
           acquired: tuple[str, float] | None = None,
           finish: bool = False) -> None:
    """Keep a single chronological stream and trim it in one transaction.

    acquired is the boot id and steady clock of the reading, if known.
    finish also closes the open owner check in the same transaction.
    """
    limit_time(db, QUERY_SECONDS)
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
    rows = history_rows(db, 3)
    if len(rows) < 3 or not all(row[2] for row in rows):
        return
    states = [(reading["mode"], reading["flags"])
              for reading in (json.loads(row[2]) for row in rows)]
    newest, oldest = (datetime.fromisoformat(rows[i][0]) for i in (0, 2))
    if (states[0] != states[1] or states[1] != states[2]
            or (newest - oldest).total_seconds() > THIN_SECONDS):
        return
    limit_time(db, QUERY_SECONDS)
    with db:
        db.execute("DELETE FROM samples WHERE stamp = ?", (rows[1][0],))


def enroll(db: sqlite3.Connection, device: str, fingerprint: str,
           stamp: datetime, reading: dict,
           acquired: tuple[str, float] | None) -> None:
    """Record who a history belongs to together with its first reading.

    Both are saved in one transaction, so a history is never left
    enrolled without a sample, or with a sample and no owner.
    """
    limit_time(db, QUERY_SECONDS)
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
    limit_time(db, QUERY_SECONDS)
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
    if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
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
        with closing(connect(path, False, busy=busy)) as db:
            still_open = "owner_unconfirmed" in owner_findings(db)
        return "owner_unconfirmed" if still_open else "owner_check_running"
    finally:
        os.close(fd)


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
    """Read one consistent window, including histories in older formats.

    Each row is (stamp, source, reading, reason, boot, monotonic).
    """
    tables = {name for name, in db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}
    columns, joins = ["stamp", "source", "reading"], ""
    if "driver_errors" in tables:
        columns.append("reason")
        joins += "LEFT JOIN driver_errors USING(stamp) "
    else:
        columns.append("NULL")
    if "acquisitions" in tables:
        columns += ["boot", "monotonic"]
        joins += "LEFT JOIN acquisitions USING(stamp) "
    else:
        columns += ["NULL", "NULL"]
    query = (f"SELECT {', '.join(columns)} FROM samples {joins}"
             "ORDER BY stamp DESC LIMIT ?")
    return db.execute(query, (limit,)).fetchall()


def legacy(reading: dict | None, reason: str | None) -> tuple:
    """Older collectors could store a startup status as a reading."""
    if reading and "WAIT" in reading["flags"]:
        return None, "driver_starting"
    if reading and "STALE" in reading["flags"]:
        return None, "driver_stale"
    return reading, reason


def clock_events(before: tuple | None, after: tuple | None,
                 seconds: float, strict: bool) -> list[str]:
    """Compare two samples' boot data with the wall time between them.

    before and after are (boot id, steady clock), with None values when
    a sample has no boot data. "reboot" marks a new boot. "clock_jump"
    marks wall time that moved by more than CLOCK_TOLERANCE seconds
    apart from the steady clock in one boot. "clock_unknown" marks a
    pair where a reboot or a clock change cannot be ruled out: boot data
    is missing on one side, or the steady clock did not move forward.
    strict is set for format 1 histories, which always save boot data
    when the system provides it; there, two samples without boot data
    are "clock_unknown" too. Older histories never saved boot data, so
    such pairs get no mark and their rows say clock_known false.
    """
    known = [bool(side) and None not in side for side in (before, after)]
    if not any(known):
        return ["clock_unknown"] if strict else []
    if not all(known):
        return ["clock_unknown"]
    if before[0] != after[0]:
        return ["reboot"]
    steady = after[1] - before[1]
    if steady <= 0:
        return ["clock_unknown"]  # the steady clock never goes back
    if abs(seconds - steady) > CLOCK_TOLERANCE:
        return ["clock_jump"]
    return []


def steady_seconds(before: tuple | None, after: tuple,
                   events: list[str]) -> float | None:
    """Return the steady clock time between two samples of one boot.

    It is None when either sample lacks boot data or the pair is marked
    with any clock or continuity event, so it is only given for time
    that the steady clock itself confirms.
    """
    if (events or not before or None in before or None in after
            or before[0] != after[0]):
        return None
    return round(after[1] - before[1], 6)


def timeline(db: sqlite3.Connection, limit: int = KEEP) -> list[dict]:
    """Break comparisons across missing data and long polling intervals."""
    if not 1 <= limit <= KEEP:
        raise ValueError("invalid history length")
    limit_time(db, QUERY_SECONDS)
    strict = db.execute("PRAGMA user_version").fetchone()[0] == VERSION
    result = []
    previous = last = clock = None
    for stamp, source, data, reason, *acquired in reversed(
            history_rows(db, limit)):
        now = datetime.fromisoformat(stamp)
        reading, reason = legacy(json.loads(data) if data else None, reason)
        events, steady = [], None
        if last:
            seconds = (now - last).total_seconds()
            events = clock_events(clock, acquired, seconds, strict)
            steady = steady_seconds(clock, acquired, events)
            # Either clock may show the gap: a small wall clock correction
            # can hide part of a long steady interval.
            if seconds > GAP_SECONDS or (steady or 0) > GAP_SECONDS:
                events.append("sampling_gap")
                steady = None
        if any(event in BREAKS for event in events):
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
                       "error": reason,
                       "clock_known": None not in acquired,
                       "steady_seconds": steady})
        previous, last, clock = reading, now, acquired
    return result


def reading_findings(current: dict) -> list[str]:
    """List what the newest reading itself reports as worth attention."""
    findings = []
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
    return findings


def diagnostics(rows: list[dict], recent: bool,
                owner: list[str] | None = None) -> dict:
    """Summarize reported warnings without granting maintenance permission.

    When the owner findings withhold the newest reading, it is not
    described as current: only "current_reading_withheld" is added.
    """
    findings = list(owner or [])
    current = rows[-1]["snapshot"] if rows else None
    if current is None:
        findings.append("unavailable")
        if rows and rows[-1].get("error"):
            findings.append(rows[-1]["error"])
    elif any(item in WITHHELD for item in findings):
        findings.append("current_reading_withheld")
    else:
        if not recent:
            findings.append("stale_or_future_sample")
        findings.extend(reading_findings(current))
    return {"findings": findings, "maintenance_allowed": False,
            "shutdown_allowed": False}


def battery_summary(rows: list[dict]) -> dict:
    """Describe battery readings in this window without inferring outages.

    One reading starts a period but has no duration. Time is added
    only between consecutive battery readings of one stream, never
    across a gap, reboot or clock change, nor after the last reading.
    It comes from the steady clock where a row has it, otherwise (only
    in format 0 histories) from the wall clock as an estimate.
    """
    periods = samples = 0
    previous = None
    steady = estimated = 0.0
    charges = []
    for row in rows:
        reading = row["snapshot"]
        if (not reading or reading["mode"] != "battery"
                or "CAL" in reading["flags"]):
            previous = None
            continue
        stamp = datetime.fromisoformat(row["time"])
        if any(event in BREAKS for event in row["events"]):
            previous = None
        if previous is None or row["source"] != previous[0]:
            periods += 1
        else:
            interval = (stamp - previous[1]).total_seconds()
            if not 0 < interval <= GAP_SECONDS:
                periods += 1
            elif row.get("steady_seconds") is not None:
                steady += row["steady_seconds"]
            else:
                estimated += interval
        samples += 1
        previous = (row["source"], stamp)
        if reading.get("charge_percent") is not None:
            charges.append(reading["charge_percent"])
    return {"periods": periods, "samples": samples,
            "observed_seconds": round(steady + estimated, 3) or None,
            "observed_time_basis": time_basis(steady, estimated),
            "minimum_charge_percent": min(charges, default=None)}


def time_basis(steady: float, estimated: float) -> str | None:
    """Name the clock behind an observed battery time, if there is one."""
    if estimated:
        return "wall_clock_estimate"
    return "steady_clock" if steady else None


def owner_state(owner: list[str] | None) -> str:
    """Name the owner state for the report from the owner findings.

    None means the findings were not read, so the owner is unknown.
    """
    if owner is None:
        return "unknown"
    for finding, state in OWNER_STATES:
        if finding in owner:
            return state
    return "confirmed"


def report(rows: list[dict], now: datetime,
           owner: list[str] | None = None) -> dict:
    """Mark missing, old and future observations as unusable.

    owner holds extra findings from owner_findings(), if read. Two
    separate answers come from them. current_reading_withheld says the
    newest reading must not be shown as current (see WITHHELD); then no
    sample counts as recent, while the samples stay as history.
    owner_ready is true only when the owner is positively confirmed;
    owner_state says why not otherwise.
    """
    state = owner_state(owner)
    withheld = any(item in WITHHELD for item in owner or [])
    fresh = False
    if not withheld and rows and rows[-1]["snapshot"] is not None:
        age = now - datetime.fromisoformat(rows[-1]["time"])
        fresh = 0 <= age.total_seconds() <= GAP_SECONDS
    return {"schema": "ups-history-v1", "recent_sample": fresh,
            "current_reading_withheld": withheld,
            "owner_state": state, "owner_ready": state == "confirmed",
            "reported_at": now.isoformat(), "samples": rows,
            "driver_freshness_verified": False,
            "battery_summary": battery_summary(rows),
            "diagnostics": diagnostics(rows, fresh, owner)}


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


@contextmanager
def locked(path: Path, create: bool = False) -> Iterator[None]:
    """Hold the write lock of one history while the block runs.

    Every toolkit writer (collector, enrollment and the history command)
    takes this lock, so two of them never write the same history at once.
    It fails at once with BlockingIOError if another writer holds it.
    With create, a missing file is made first, private to this account.
    """
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        flags |= os.O_CREAT
    fd = os.open(path, flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not os.path.samestat(os.fstat(fd), path.lstat()):
            raise ValueError("UPS history changed")
        yield
    finally:
        os.close(fd)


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
    with locked(args.database, create=True):
        require_current(args.database)
        with closing(connect(args.database, True)) as db:
            # Enrolled histories are written only by the collector,
            # which checks that the reading comes from the owner.
            if db.execute("SELECT 1 FROM enrollment").fetchone():
                raise ValueError("enrolled UPS history is written by the "
                                 "collector only")
            reading = record(db, args)
            return reading is not None, timeline(db, 2)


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
            with closing(connect(args.database, False)) as db:
                rows = timeline(db, KEEP)
        result = report(rows[-1:] if writing else rows,
                        datetime.now(timezone.utc))
        print(render(result) if args.html else json.dumps(result))
        return 0 if success else 1
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        logger.error("History operation failed ({})", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
