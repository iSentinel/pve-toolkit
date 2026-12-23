"""Start the history of one local UPS so the collector may record it.

Enrollment reads the UPS once, stores a fingerprint of its maker, model
and serial number (never the values themselves) and saves this first
reading. From then on the collector only adds readings from that same
UPS. If another UPS later answers to the same name, nothing is saved
until the old history is moved aside and the new UPS is enrolled.

Histories in the older format 0 have no owner. They stay readable but
are never enrolled or written again: move such a file aside and enroll
the UPS to start a new history.
"""

import argparse
import json
import sqlite3
import stat
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from . import ups_api, ups_history
from . import ups_observation as ups


def prepare_folder(folder: Path) -> None:
    """Create the private history folder if needed and check it."""
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        pass
    ups_api.private(folder, stat.S_IFDIR, 0o700)


def check_empty(db: sqlite3.Connection) -> None:
    """Allow only a current-format history with no owner and no samples.

    Such a file is left behind when an earlier enrollment could not read
    the UPS. Anything else is never taken over automatically.
    """
    if db.execute("PRAGMA user_version").fetchone()[0] != ups_history.VERSION:
        raise ValueError("older UPS history is kept read-only")
    if db.execute("SELECT 1 FROM enrollment").fetchone():
        raise ValueError("UPS history is already enrolled")
    if db.execute("SELECT 1 FROM samples").fetchone():
        raise ValueError("UPS history already holds samples")


def enroll(name: str, folder: Path, unverified: bool = False) -> None:
    """Enroll one UPS and save its first reading.

    Nothing is saved if the UPS cannot be read. Enrolling a UPS that is
    already enrolled fails and changes nothing. A UPS without a serial
    number is enrolled only with unverified set.
    """
    if not ups.NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    prepare_folder(folder)
    path = folder / f"{name}.db"
    with ups_history.locked(path, create=True):
        ups_api.private(path, stat.S_IFREG, 0o600)
        ups_history.require_current(path)
        with closing(ups_history.connect(path, True)) as db:
            check_empty(db)
            raw = ups.query(name)
            reading = ups.snapshot(raw)
            owner = ups.owner_fingerprint(ups.identity(raw), unverified)
            ups_history.enroll(db, name, owner, datetime.now(timezone.utc),
                               reading, ups_history.acquisition())


def resume(name: str, folder: Path) -> None:
    """Finish an interrupted owner check by reading the UPS again.

    The same UPS clears the check. A different one blocks the history,
    as the collector would have done.
    """
    path = folder / f"{name}.db"
    with ups_history.locked(path):
        ups_api.private(path, stat.S_IFREG, 0o600)
        ups_history.require_current(path)
        with closing(ups_history.connect(path, True, create=False)) as db:
            row = db.execute("SELECT device, fingerprint, blocked, pending "
                             "FROM enrollment").fetchall()
            if len(row) != 1 or row[0][0] != name:
                raise ValueError("UPS history is not enrolled")
            if row[0][2] is not None:
                raise ValueError("UPS history is blocked")
            if row[0][3] is None:
                raise ValueError("no unfinished check to confirm")
            try:
                ups.check_identity(ups.query(name), row[0][1])
            except ups.DeviceChanged:
                ups_history.block(db, datetime.now(timezone.utc))
                raise ValueError("a different UPS answers to this name")
            ups_history.set_owner_state(db, "pending", None)


def main() -> int:
    """Print one JSON line: PASS with the device, or FAIL with a reason."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.
                                     RawDescriptionHelpFormatter)
    parser.add_argument("--ups", required=True, help="Local NUT name")
    parser.add_argument("--accept-unverified", action="store_true",
                        help="Enroll a UPS that reports no serial number. "
                        "Another unit of the same model could then not "
                        "be told apart; the history says so")
    parser.add_argument("--resume", action="store_true",
                        help="Confirm the owner after an interrupted check "
                        "(the collector reports UNCONFIRMED)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the plan without reading or writing")
    args = parser.parse_args()
    try:
        command = ups.command(args.ups)
        if args.dry_run:
            print(json.dumps({"command": command, "dry_run": True,
                              "folder": str(ups_api.DIRECTORY)}))
            return 0
        if args.resume:
            resume(args.ups, ups_api.DIRECTORY)
        else:
            enroll(args.ups, ups_api.DIRECTORY, args.accept_unverified)
    except (OSError, ValueError, sqlite3.Error,
            subprocess.TimeoutExpired) as exc:
        reason = ("history database error" if isinstance(exc, sqlite3.Error)
                  else ups.failure_reason(exc))
        logger.error("UPS enrollment failed ({})", reason)
        print(json.dumps({"result": "FAIL", "error": reason}))
        return 1
    key = "resumed" if args.resume else "enrolled"
    print(json.dumps({"result": "PASS", key: args.ups}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
