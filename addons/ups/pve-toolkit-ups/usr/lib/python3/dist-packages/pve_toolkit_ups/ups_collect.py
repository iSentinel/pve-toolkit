"""Poll one explicitly selected local UPS with an existing private history."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from loguru import logger

from . import ups_api, ups_history, ups_observation


def verify_stream(db: sqlite3.Connection, name: str) -> str:
    """Check the owner and all stored sources before contacting NUT.

    Returns the enrolled fingerprint of the UPS.
    """
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8192)
    if db.execute("PRAGMA user_version").fetchone()[0] != ups_history.VERSION:
        raise ValueError("UPS history is not enrolled for this device")
    owners = db.execute("SELECT device, fingerprint, blocked, pending "
                        "FROM enrollment LIMIT 2").fetchall()
    if len(owners) != 1 or owners[0][0] != name or \
            not ups_observation.FINGERPRINT.fullmatch(owners[0][1]):
        raise ValueError("UPS history is not enrolled for this device")
    if owners[0][2] is not None:
        # A different UPS was seen before. This stays so even if the
        # first UPS answers again, until the history is replaced.
        raise ups_observation.DeviceChanged("history is blocked")
    if owners[0][3] is not None:
        raise ups_history.OwnerUnconfirmed("earlier check unfinished")
    rows = db.execute("SELECT source FROM samples LIMIT ?",
                      (ups_history.KEEP + 1,)).fetchall()
    if not rows or len(rows) > ups_history.KEEP:
        raise ValueError("expected a populated UPS history")
    if any(source != f"nut:{name}" for source, in rows):
        raise ValueError("unexpected UPS history source")
    return owners[0][1]


def collect(name: str) -> bool:
    """Append one sample. Reject overlaps for the same device."""
    if not ups_observation.NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    path = ups_api.inventory(ups_api.DIRECTORY).get(name)
    if path is None:
        raise ValueError("UPS history not registered")
    # Each device has its own lock, so separate devices stay independent
    # even when their timers coincide.
    with ups_history.locked(path):
        ups_history.require_current(path)
        with closing(ups_history.connect(path, True, create=False)) as db:
            expected = verify_stream(db, name)
            # Saved before the query, cleared with its result.
            ups_history.set_owner_state(db, "pending",
                                        datetime.now(timezone.utc))
            try:
                return ups_history.record(db, argparse.Namespace(
                    ups=name, simulate=None,
                ), expected)
            except ups_observation.DeviceChanged:
                ups_history.block(db, datetime.now(timezone.utc))
                raise
            except ups_history.ClockBehind:
                # The identity check passed or nothing was read.
                ups_history.set_owner_state(db, "pending", None)
                raise


def outcome(name: str) -> dict:
    """Run one collection and describe the result for the journal."""
    try:
        available = collect(name)
        return {"result": "PASS" if available else "UNAVAILABLE"}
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
