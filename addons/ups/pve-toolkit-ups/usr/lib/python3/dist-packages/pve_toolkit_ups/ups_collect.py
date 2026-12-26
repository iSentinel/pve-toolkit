"""Poll one explicitly selected local UPS with an existing private history.

Each reading also updates the log of power cuts and the hourly values.
While the UPS runs on battery, systemd is asked for the next reading in 10
seconds instead of 60. This only works while regular collection is turned
on.
"""

import argparse
import json
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone

from loguru import logger

from . import ups_api, ups_database, ups_history, ups_observation, ups_outages
from . import ups_trends

# This timer starts the collector once, 10 seconds after it was started.
BATTERY_TIMER = "pve-toolkit-ups-battery@{}.timer"
SYSTEMCTL_TIMEOUT = 3


def verify_stream(db: sqlite3.Connection, name: str, *,
                  resuming: bool = False) -> str:
    """Check the owner and all stored sources before contacting NUT.

    Return the enrolled fingerprint. Only an explicit resume may check
    a pending history, and it must find an unfinished check.
    """
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8192)
    if db.execute("PRAGMA user_version").fetchone()[0] != ups_database.VERSION:
        raise ValueError("UPS history is not enrolled for this device")
    owners = db.execute("SELECT device, fingerprint, blocked, pending "
                        "FROM enrollment LIMIT 2").fetchall()
    if (len(owners) != 1 or owners[0][0] != name
            or not isinstance(owners[0][1], str)
            or not ups_observation.FINGERPRINT.fullmatch(owners[0][1])):
        raise ValueError("UPS history is not enrolled for this device")
    if owners[0][2] is not None:
        # A different UPS was seen before. This stays so even if the
        # first UPS answers again, until the history is replaced.
        raise ups_observation.DeviceChanged("history is blocked")
    pending = owners[0][3] is not None
    if resuming and not pending:
        raise ValueError("no unfinished check to confirm")
    if pending and not resuming:
        raise ups_history.OwnerUnconfirmed("earlier check unfinished")
    rows = db.execute("SELECT source FROM samples LIMIT ?",
                      (ups_database.KEEP + 1,)).fetchall()
    if not rows or len(rows) > ups_database.KEEP:
        raise ValueError("expected a populated UPS history")
    if any(source != f"nut:{name}" for source, in rows):
        raise ValueError("unexpected UPS history source")
    return owners[0][1]


def after_reading(db: sqlite3.Connection, name: str,
                  reading: dict | None) -> None:
    """Update what is kept for a year and thin out frequent readings.

    The reading is saved already, so a failure here only leads to a line in
    the journal. The next run adds what is missing. Frequent readings are
    dropped only after both files have taken them over.
    """
    complete = True
    for title, update in (("Log of power cuts", ups_outages.update),
                          ("Hourly values", ups_trends.update)):
        try:
            update(ups_api.DIRECTORY, name, db)
        except (OSError, ValueError, sqlite3.Error) as exc:
            complete = False
            logger.error("{} of {} not updated ({})", title, name,
                         type(exc).__name__)
    if complete and reading and ups_outages.on_battery(False, reading):
        try:
            ups_history.thin(db)
        except sqlite3.Error as exc:
            logger.error("Frequent readings of {} not thinned out ({})",
                         name, type(exc).__name__)


def read_again_soon(name: str) -> None:
    """Start the timer for the next reading of a UPS on battery.

    Every reading on battery starts it again. So it ends by itself when
    mains power is back. Without it the next reading follows as usual.
    """
    try:
        done = subprocess.run(
            ["/usr/bin/systemctl", "restart", "--no-block",
             BATTERY_TIMER.format(name)], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=SYSTEMCTL_TIMEOUT)
        if done.returncode:
            # This text comes from systemd and only names the unit.
            logger.warning("systemctl: {}", done.stderr.strip())
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("Frequent readings not started ({})",
                       type(exc).__name__)


def collect(name: str) -> dict | None:
    """Append one sample and return the reading, or None if it is missing.

    Overlaps for the same device are rejected.
    """
    if not ups_observation.NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    path = ups_api.inventory(ups_api.DIRECTORY).get(name)
    if path is None:
        raise ValueError("UPS history not registered")
    # Each device has its own lock, so separate devices stay independent
    # even when their timers coincide.
    with ups_database.locked(path):
        ups_database.require_current(path)
        with closing(ups_database.connect(path, True, create=False)) as db:
            expected = verify_stream(db, name)
            # Saved before the query, cleared with its result.
            ups_history.set_owner_state(db, "pending",
                                        datetime.now(timezone.utc))
            try:
                reading = ups_history.record(db, argparse.Namespace(
                    ups=name, simulate=None,
                ), expected)
            except ups_observation.DeviceChanged:
                ups_history.block(db, datetime.now(timezone.utc))
                raise
            except ups_history.ClockBehind:
                # The identity check passed or nothing was read.
                ups_history.set_owner_state(db, "pending", None)
                raise
            after_reading(db, name, reading)
            return reading


def outcome(name: str) -> dict:
    """Run one collection and describe the result for the journal."""
    try:
        reading = collect(name)
        if reading and ups_outages.on_battery(False, reading):
            read_again_soon(name)
        return {"result": "PASS" if reading else "UNAVAILABLE"}
    except ups_observation.DeviceChanged:
        logger.warning("UPS sample not saved: the UPS answering to {} is "
                       "not the one this history was enrolled for. The "
                       "history is now blocked; its samples are unchanged. "
                       "Move it aside and enroll again to start a new "
                       "one.", name)
        return {"result": "DEVICE_CHANGED"}
    except ups_history.OwnerUnconfirmed:
        logger.warning("UPS sample not saved: an earlier check of {} was "
                       "interrupted before its result was saved, so it is "
                       "not known which UPS answered. Run 'pve-toolkit-ups "
                       "enroll --ups {} --resume' to check again.",
                       name, name)
        return {"result": "UNCONFIRMED"}
    except ups_history.ClockBehind as exc:
        # Not a broken history: say plainly what to wait for.
        logger.warning("UPS sample not saved: the system clock is earlier "
                       "than the newest saved sample ({}). Saved samples "
                       "are unchanged. Recording resumes once the clock "
                       "passes that sample.", exc.kind)
        return {"result": "CLOCK_BEHIND", "clock": exc.kind}
    except (OSError, ValueError, sqlite3.Error) as exc:
        logger.error("UPS collection failed ({})", type(exc).__name__)
        return {"result": "FAIL"}


def main() -> int:
    """Report the outcome without exposing measurements in the journal."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--ups", required=True, help="Registered NUT name")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the command without reading or writing")
    args = parser.parse_args()
    try:
        command = ups_observation.command(args.ups)
    except ValueError:
        logger.error("UPS collection failed (invalid name)")
        print(json.dumps({"result": "FAIL", "recorded": False}))
        return 1
    if args.dry_run:
        print(json.dumps({"command": command, "dry_run": True}))
        return 0
    result = outcome(args.ups)
    result["recorded"] = result["result"] in ("PASS", "UNAVAILABLE")
    print(json.dumps(result))
    return 0 if result["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
