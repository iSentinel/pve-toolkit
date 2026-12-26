"""Read private node history for the authenticated PVE GET handler."""

import argparse
import json
import os
import socket
import sqlite3
import stat
import time
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from . import ups_outages, ups_trends
from .ups_database import private
from .ups_inventory import MAX_DEVICES
from .ups_observation import NAME
from .ups_reader import NODE, WINDOW, read_window

DIRECTORY = Path("/var/lib/pve-toolkit-ups")
# The PVE route stops this helper after 6 seconds. Listing devices must
# finish well before that, even when several histories are busy.
LIST_BUDGET = 3.0
# How long to wait for one busy history while listing devices.
LIST_BUSY = 0.2
# Errors that mean one history cannot be read. Unsafe permissions
# (PermissionError) are not listed: they still stop the whole request.
# Device states in the list: readable, held by a writer, damaged or of
# an unknown format, or not looked at before the time ran out.
STATES = ("ok", "busy", "unreadable", "not_checked")
# Exit code when the named UPS has no history here. The native route
# turns it into "404 Not Found"; every other failure is exit 1.
UNKNOWN_DEVICE = 4
# What can be read about one UPS besides its recent readings.
REPORTS = ("history", "outages", *ups_trends.PERIODS)
UNREADABLE = (ValueError, sqlite3.Error, KeyError, TypeError,
              OverflowError, RecursionError)


class UnknownDevice(ValueError):
    """The requested UPS name is valid but has no history on this node."""


def inventory(folder: Path) -> dict[str, Path]:
    """Accept only direct, private device databases in the fixed directory."""
    try:
        private(folder, stat.S_IFDIR, 0o700)
    except FileNotFoundError:
        return {}
    files = {}
    with os.scandir(folder) as entries:
        for number, entry in enumerate(entries, 1):
            if number > MAX_DEVICES * 4:
                raise ValueError("UPS directory limit exceeded")
            if not entry.name.endswith(".db"):
                continue
            name = entry.name[:-3]
            if not NAME.fullmatch(name) or len(files) >= MAX_DEVICES:
                raise ValueError("invalid UPS inventory")
            path = folder / entry.name
            private(path, stat.S_IFREG, 0o600)
            files[name] = path
    return files


def require_local(node: str) -> None:
    """Refuse any name but the one of the node this program runs on."""
    local = socket.gethostname().split(".", 1)[0]
    if node != local or node == "localhost" or not NODE.fullmatch(node):
        raise ValueError("explicit local node required")


def response(node: str, device: str | None, report: str = "history") -> dict:
    """Return the device names, or one of the REPORTS about one device."""
    require_local(node)
    if device is not None and not NAME.fullmatch(device):
        raise ValueError("invalid UPS name")
    files = inventory(DIRECTORY)
    if device is not None:
        if device not in files:
            raise UnknownDevice("unknown local UPS")
        now = datetime.now(timezone.utc)
        if report == "outages":
            return {**ups_outages.report(DIRECTORY, device, now),
                    "node": node}
        if report in ups_trends.PERIODS:
            return {**ups_trends.report(DIRECTORY, device, report, now),
                    "node": node}
        return read_window(files[device], node, device)
    return device_list(node, files)


def device_list(node: str, files: dict[str, Path]) -> dict:
    """List devices whose history window can be read right now.

    "devices" holds the readable names. "unavailable" counts the others,
    so an empty node and unreadable histories can be told apart, even by
    an older browser view. "states" gives every device one of the codes
    in STATES. No paths or error texts leave this function.
    """
    found = read_devices(node, files, LIST_BUDGET)
    states = {name: state for name, (state, _) in found.items()}
    readable = sorted(name for name, state in states.items() if state == "ok")
    return {"schema": "ups-devices-v1", "node": node, "devices": readable,
            "unavailable": len(files) - len(readable),
            "states": [{"device": name, "state": states[name]}
                       for name in sorted(states)]}


def read_devices(node: str, files: dict[str, Path], seconds: float,
                 limit: int = WINDOW) -> dict[str, tuple[str, dict | None]]:
    """Read the newest samples of all devices within a time limit.

    Returns one of the codes in STATES and the report for every device.
    The report is None unless the state is "ok".
    """
    deadline = time.monotonic() + seconds
    found = dict.fromkeys(files, ("not_checked", None))
    # First look at every device without waiting, so busy histories early
    # in the list cannot use up the time that later devices need.
    for name, path in sorted(files.items()):
        if time.monotonic() >= deadline:
            break
        found[name] = _read(path, node, name, 0, limit)
    # Then give each busy history a short wait while time remains.
    for name in sorted(files):
        if found[name][0] == "busy" and time.monotonic() < deadline:
            found[name] = _read(files[name], node, name, LIST_BUSY, limit)
    return found


def _read(path: Path, node: str, name: str, busy: float,
          limit: int) -> tuple[str, dict | None]:
    """Read one history like a direct request does.

    The state is "ok", "busy" when another process holds the history, or
    "unreadable" when the history cannot be read.
    """
    try:
        return "ok", read_window(path, node, name, limit, busy)
    except sqlite3.OperationalError as exc:
        # The low byte of the SQLite code is the basic error kind.
        if (getattr(exc, "sqlite_errorcode", 0) & 0xFF) == sqlite3.SQLITE_BUSY:
            return "busy", None
        _skipped(name, exc)
        return "unreadable", None
    except UNREADABLE as exc:
        _skipped(name, exc)
        return "unreadable", None


def _skipped(name: str, error: Exception) -> None:
    """Say in the log which device was left out of the list and why."""
    logger.warning("UPS {} skipped: history unreadable ({})",
                   name, type(error).__name__)


def main() -> int:
    """Never emit a partial response, a database path or raw client data."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--node", required=True, help="Explicit local node")
    parser.add_argument("--device", help="NUT name, omit to list devices")
    parser.add_argument("--report", choices=REPORTS, default="history",
                        help="Recent readings, the log of power cuts, or "
                        "values for charts of a month or a year")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the operation without reading history")
    args = parser.parse_args()
    if args.report != "history" and not args.device:
        parser.error("--report needs --device")
    if args.dry_run:
        print(json.dumps({"operation": "history" if args.device else "list"}))
        return 0
    try:
        data = response(args.node, args.device, args.report)
        print(json.dumps(data, allow_nan=False))
        return 0
    except UnknownDevice:
        logger.warning("UPS history requested for a name with no history")
        return UNKNOWN_DEVICE
    except (OSError, *UNREADABLE) as exc:
        logger.error("UPS history unavailable ({})", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
