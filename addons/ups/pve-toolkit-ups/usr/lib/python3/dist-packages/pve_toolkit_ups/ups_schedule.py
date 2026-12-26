"""Turn the regular collection for one enrolled UPS on or off.

Turning it on starts the collector timer now and again after every
reboot. Turning it off stops the timer and keeps it off, and with it the
more frequent readings of a UPS that runs on battery. Saved
histories are never changed. Repeating a command is safe.

The result is what systemd reports afterwards, not what the command was
meant to do. "boot" says whether the timer starts after a reboot and
"timer" whether it runs now. A failure can leave only one of them
changed; "unknown" means systemd did not say. Repeat the command then.

Exit codes: 0 done, 1 failed or not certain, 2 wrong options.
"""

import argparse
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

from loguru import logger

from . import ups_api, ups_collect, ups_database, ups_history
from . import ups_observation as ups

TIMER = "pve-toolkit-ups-collect@{}.timer"
# Turning the timer off may first wait for systemd to finish other work.
TIMEOUT = 30
# Asking for the state needs no waiting for other work.
STATE_TIMEOUT = 5
SYSTEMCTL = "/usr/bin/systemctl"
# The answers that mean "on" and "off". Anything else, such as a timer
# that is still starting or a boot link lost at the next reboot, is
# neither, so it never counts as done.
BOOT = {True: ("enabled",), False: ("disabled", "not-found")}
RUNNING = {True: ("active",), False: ("inactive", "failed")}


def command(name: str, enable: bool) -> list[str]:
    """Return the systemctl call for the timer of one UPS."""
    if not ups.NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    action = "enable" if enable else "disable"
    return [SYSTEMCTL, action, "--now", TIMER.format(name)]


def require_enrolled(name: str, folder: Path) -> None:
    """Refuse a UPS whose readings the collector would not save.

    The history is only read. A check that is open because a collector
    runs right now is accepted. One that was interrupted is not: until
    it is confirmed, the collector saves nothing.
    """
    path = ups_api.inventory(folder).get(name)
    if path is None:
        raise ValueError(f"UPS is not enrolled; run 'pve-toolkit-ups "
                         f"enroll --ups {name}' first")
    ups_database.require_current(path)
    try:
        with closing(ups_database.connect(path, False)) as db:
            ups_collect.verify_stream(db, name)
    except ups_history.OwnerUnconfirmed:
        if ups_history.pending_finding(path) == "owner_unconfirmed":
            raise ValueError(f"an earlier check was interrupted; run "
                             f"'pve-toolkit-ups enroll --ups {name} "
                             f"--resume' first") from None


def ask(question: str, name: str) -> str:
    """Return systemd's one-word answer about a timer, or "unknown"."""
    try:
        done = subprocess.run([SYSTEMCTL, question, TIMER.format(name)],
                              stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=STATE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    # The exit code is not an error here: "disabled" also returns 1.
    return done.stdout.strip() or "unknown"


def schedule(name: str, enable: bool) -> dict:
    """Change the timer and return what systemd reports afterwards.

    systemctl can change the boot link and then fail or time out while it
    starts or stops the timer. So its exit code only leads to a log line,
    and the state it left behind decides about success.
    """
    planned = command(name, enable)
    if enable:
        require_enrolled(name, ups_api.DIRECTORY)
    try:
        done = subprocess.run(planned, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True,
                              timeout=TIMEOUT)
        if done.returncode:
            # This text comes from systemd and only names the unit.
            logger.warning("systemctl: {}", done.stderr.strip())
    except subprocess.TimeoutExpired:
        logger.warning("systemctl did not finish in {} seconds", TIMEOUT)
    state = {"boot": ask("is-enabled", name),
             "timer": ask("is-active", name)}
    reached = (state["boot"] in BOOT[enable]
               and state["timer"] in RUNNING[enable])
    return {"result": "PASS" if reached else "FAIL", "ups": name, **state}


def failure(error: Exception) -> str:
    """Give the operator a short reason."""
    if isinstance(error, ups.DeviceChanged):
        return "a different UPS answered; its history is blocked"
    if isinstance(error, sqlite3.Error):
        return "history database error"
    if isinstance(error, ValueError):
        return str(error)
    return "cannot read the UPS history or run systemctl"


def main() -> int:
    """Print one JSON line with the result and the state of the timer."""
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
        result = schedule(args.ups, args.enable)
    except (OSError, ValueError, sqlite3.Error, ups.DeviceChanged) as exc:
        reason = failure(exc)
        logger.error("UPS schedule not changed ({})", reason)
        print(json.dumps({"result": "FAIL", "error": reason}))
        return 1
    if result["result"] == "FAIL":
        result["error"] = "systemd did not reach the requested state"
        logger.error("UPS schedule is not as requested (boot: {}, timer: {})",
                     result["boot"], result["timer"])
    print(json.dumps(result))
    return 0 if result["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
