"""Poll one explicitly selected local UPS with an existing private history."""

import argparse
import fcntl
import json
import os
import sqlite3
from contextlib import closing

from loguru import logger

from . import ups_api, ups_history, ups_observation


def verify_stream(db: sqlite3.Connection, name: str) -> None:
    """Check all stored sources before contacting the local NUT server."""
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8192)
    rows = db.execute("SELECT source FROM samples LIMIT ?",
                      (ups_history.KEEP + 1,)).fetchall()
    if not rows or len(rows) > ups_history.KEEP:
        raise ValueError("expected a populated UPS history")
    if any(source != f"nut:{name}" for source, in rows):
        raise ValueError("unexpected UPS history source")


def collect(name: str) -> bool:
    """Append one sample. Reject overlaps for the same device."""
    if not ups_observation.NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    path = ups_api.inventory(ups_api.DIRECTORY).get(name)
    if path is None:
        raise ValueError("UPS history not registered")
    # Keep separate devices independent even when their timers coincide.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not os.path.samestat(os.fstat(fd), path.lstat()):
            raise ValueError("UPS history changed")
        with closing(ups_history.connect(path, True, create=False)) as db:
            verify_stream(db, name)
            return ups_history.record(db, argparse.Namespace(
                ups=name, simulate=None,
            ))
    finally:
        os.close(fd)


def main() -> int:
    """Report the outcome without exposing measurements in the journal."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--ups", required=True, help="Registered NUT name")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the command without reading or writing")
    args = parser.parse_args()
    try:
        command = ups_observation.command(args.ups)
        if args.dry_run:
            print(json.dumps({"command": command, "dry_run": True}))
            return 0
        available = collect(args.ups)
        result = "PASS" if available else "UNAVAILABLE"
    except ups_history.ClockBehind:
        # Not a broken history: say plainly what to wait for.
        logger.warning("UPS sample not saved: the system clock is earlier "
                       "than the newest saved sample. Saved samples are "
                       "unchanged. Recording resumes once the clock "
                       "passes that sample.")
        result = "CLOCK_BEHIND"
    except (OSError, ValueError, sqlite3.Error) as exc:
        logger.error("UPS collection failed ({})", type(exc).__name__)
        result = "FAIL"
    recorded = result in ("PASS", "UNAVAILABLE")
    print(json.dumps({"result": result, "recorded": recorded}))
    return 0 if result == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
