"""Start the history of one local UPS so the collector may record it.

Enrollment reads the UPS once, stores a fingerprint of its maker, model
and serial number (never the values themselves) and saves this first
reading. From then on the collector only adds readings from that same
UPS. If another UPS later answers to the same name, nothing is saved
until the old history is moved aside and the new UPS is enrolled.

An existing history without an owner, for example one written by an
older version, is adopted: the UPS that answers now becomes its owner.
"""

import argparse
import json
import os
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


def check_adoptable(db: sqlite3.Connection, name: str) -> None:
    """Refuse a history that has an owner or holds other sources."""
    if db.execute("SELECT 1 FROM enrollment").fetchone():
        raise ValueError("UPS history is already enrolled")
    sources = db.execute("SELECT DISTINCT source FROM samples "
                         "LIMIT 2").fetchall()
    if sources not in ([], [(f"nut:{name}",)]):
        raise ValueError("UPS history holds other sources")


def enroll(name: str, folder: Path) -> str:
    """Enroll one UPS. Returns "new" or "adopted".

    Nothing is saved if the UPS cannot be read. Enrolling a UPS that is
    already enrolled fails and changes nothing.
    """
    if not ups.NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    prepare_folder(folder)
    path = folder / f"{name}.db"
    kind = "adopted" if os.path.lexists(path) else "new"
    with ups_history.locked(path, create=True):
        ups_api.private(path, stat.S_IFREG, 0o600)
        with closing(ups_history.connect(path, True)) as db:
            ups_history.upgrade(db)
            check_adoptable(db, name)
            raw = ups.query(name)
            reading = ups.snapshot(raw)
            ups_history.enroll(db, name, ups.fingerprint(ups.identity(raw)),
                               datetime.now(timezone.utc), reading,
                               ups_history.acquisition())
    return kind


def main() -> int:
    """Print one JSON line: PASS with the kind, or FAIL with a reason."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.
                                     RawDescriptionHelpFormatter)
    parser.add_argument("--ups", required=True, help="Local NUT name")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the plan without reading or writing")
    args = parser.parse_args()
    try:
        command = ups.command(args.ups)
        if args.dry_run:
            print(json.dumps({"command": command, "dry_run": True,
                              "folder": str(ups_api.DIRECTORY)}))
            return 0
        kind = enroll(args.ups, ups_api.DIRECTORY)
    except (OSError, ValueError, sqlite3.Error,
            subprocess.TimeoutExpired) as exc:
        reason = ("history database error" if isinstance(exc, sqlite3.Error)
                  else ups.failure_reason(exc))
        logger.error("UPS enrollment failed ({})", reason)
        print(json.dumps({"result": "FAIL", "error": reason}))
        return 1
    print(json.dumps({"result": "PASS", "enrolled": kind}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
