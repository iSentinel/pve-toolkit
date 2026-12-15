"""Read private node history for the authenticated PVE GET handler."""

import argparse
import json
import os
import socket
import sqlite3
import stat
from pathlib import Path

from loguru import logger

from .ups_inventory import MAX_DEVICES
from .ups_observation import NAME
from .ups_reader import NODE, read_window

DIRECTORY = Path("/var/lib/pve-toolkit-ups")


def private(path: Path, kind: int, mode: int) -> None:
    """Require private files belonging to the local execution account."""
    info = path.lstat()
    if (stat.S_IFMT(info.st_mode) != kind or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != mode):
        raise PermissionError("unsafe UPS history permissions")
    if kind == stat.S_IFREG and info.st_nlink != 1:
        raise PermissionError("unexpected UPS history link")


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


def response(node: str, device: str | None) -> dict:
    """Return local device names or the selected read-only history window."""
    local = socket.gethostname().split(".", 1)[0]
    if node != local or node == "localhost" or not NODE.fullmatch(node):
        raise ValueError("explicit local node required")
    if device is not None and not NAME.fullmatch(device):
        raise ValueError("invalid UPS name")
    files = inventory(DIRECTORY)
    if device is not None:
        if device not in files:
            raise ValueError("unknown local UPS")
        return read_window(files[device], node, device)
    readable = [name for name, path in files.items()
                if _readable(path, node, name)]
    return {"schema": "ups-devices-v1", "node": node,
            "devices": sorted(readable)}


def _readable(path: Path, node: str, name: str) -> bool:
    """Check one device so a damaged history cannot hide the others.

    Unsafe permissions are not caught here: they still stop the whole
    request, because they may mean someone tampered with the directory.
    """
    try:
        read_window(path, node, name, limit=1)
    except (ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        # Leave the device out of the list and say why in the log.
        logger.warning("UPS {} skipped: history unreadable ({})",
                       name, type(exc).__name__)
        return False
    return True


def main() -> int:
    """Never emit a partial response, a database path or raw client data."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--node", required=True, help="Explicit local node")
    parser.add_argument("--device", help="NUT name, omit to list devices")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the operation without reading history")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"operation": "history" if args.device else "list"}))
        return 0
    try:
        data = response(args.node, args.device)
        print(json.dumps(data, allow_nan=False))
        return 0
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError,
            OverflowError, RecursionError) as exc:
        logger.error("UPS history unavailable ({})", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
