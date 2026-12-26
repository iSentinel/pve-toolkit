"""Open the private history file of one UPS safely.

Only files with exactly the known tables are used. This module checks the
file, its size and its permissions, and holds the write lock. ups_history
writes the readings, ups_timeline explains them.
"""

import fcntl
import os
import sqlite3
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# Most readings that one history keeps.
KEEP = 1440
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
# Start of a valid SQLite file. Bytes 18 and 19 hold the journal format:
# 1 is the classic rollback journal, 2 is WAL, which is never used here.
HEADER = b"SQLite format 3\x00"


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
