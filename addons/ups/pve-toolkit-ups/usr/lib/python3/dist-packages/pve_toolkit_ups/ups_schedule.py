"""Turn the regular collection for one enrolled UPS on or off.

Turning it on starts the collector timer now and again after every
reboot. Turning it off stops the timer and keeps it off. Saved
histories are never changed. Repeating a command is safe.

Exit codes: 0 done, 1 failed (the reason is printed), 2 wrong options.
"""

import argparse
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

from loguru import logger

from . import ups_api, ups_collect, ups_history
from . import ups_observation as ups

TIMER = "pve-toolkit-ups-collect@{}.timer"
# Turning the timer off may first wait for systemd to finish other work.
TIMEOUT = 30


def command(name: str, enable: bool) -> list[str]:
    """Return the systemctl call for the timer of one UPS."""
    if not ups.NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    action = "enable" if enable else "disable"
    return ["/usr/bin/systemctl", action, "--now", TIMER.format(name)]


def require_enrolled(name: str, folder: Path) -> None:
    """Refuse a UPS whose readings the collector would not save.

    The history is only read. A check that is still open is accepted,
    because every normal collection opens one for a moment.
    """
    path = ups_api.inventory(folder).get(name)
    if path is None:
        raise ValueError(f"UPS is not enrolled; run 'pve-toolkit-ups "
                         f"enroll --ups {name}' first")
    ups_history.require_current(path)
    with closing(ups_history.connect(path, False)) as db:
        try:
            ups_collect.verify_stream(db, name)
        except ups_history.OwnerUnconfirmed:
            pass


def schedule(name: str, enable: bool) -> None:
    """Check the UPS when turning collection on, then ask systemd."""
    planned = command(name, enable)
    if enable:
        require_enrolled(name, ups_api.DIRECTORY)
    done = subprocess.run(planned, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=TIMEOUT)
    if done.returncode:
        # This text comes from systemd and only names the unit.
        logger.error("systemctl: {}", done.stderr.strip())
        raise ValueError("systemd refused the change")


def failure(error: Exception) -> str:
    """Give the operator a short reason."""
    if isinstance(error, ups.DeviceChanged):
        return "a different UPS answered; its history is blocked"
    if isinstance(error, sqlite3.Error):
        return "history database error"
    if isinstance(error, subprocess.TimeoutExpired):
        return "systemd did not answer in time"
    if isinstance(error, ValueError):
        return str(error)
    return "cannot read the UPS history or run systemctl"


def main() -> int:
    """Print one JSON line: PASS with the new setting, or FAIL and why."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.
                                     RawDescriptionHelpFormatter)
    parser.add_argument("--ups", required=True, help="Enrolled NUT name")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--enable", action="store_true",
                        help="Collect every minute, also after a reboot")
    action.add_argument("--disable", action="store_true",
                        help="Stop collecting and do not start it again")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the plan without changing anything")
    args = parser.parse_args()
    try:
        if args.dry_run:
            print(json.dumps({"command": command(args.ups, args.enable),
                              "dry_run": True}))
            return 0
        schedule(args.ups, args.enable)
    except (OSError, ValueError, sqlite3.Error, ups.DeviceChanged,
            subprocess.TimeoutExpired) as exc:
        reason = failure(exc)
        logger.error("UPS schedule not changed ({})", reason)
        print(json.dumps({"result": "FAIL", "error": reason}))
        return 1
    print(json.dumps({"result": "PASS", "ups": args.ups,
                      "enabled": args.enable}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
