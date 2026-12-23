"""Check local NUT serial mappings without opening any ports."""

import argparse
import json
import re
import stat
import subprocess
import time
from collections import Counter
from pathlib import Path

from loguru import logger

from . import ups_observation as ups

MAX_DEVICES = 16
BUDGET = 15
TTY = re.compile(r"/dev/tty(?:USB|ACM|S)[0-9]{1,5}")
LINK = re.compile(r"/dev/serial/by-(?:id|path)/[A-Za-z0-9_+.,:-]{1,240}")
KEYS = {"driver.name", "driver.parameter.port"}


def endpoint(port: str) -> tuple[str, str | int] | None:
    """Compare Linux device numbers across aliases without serial I/O."""
    if not TTY.fullmatch(port) and not LINK.fullmatch(port):
        return None
    try:
        target = Path(port).resolve(strict=True)
        if TTY.fullmatch(str(target)):
            info = target.stat()
            if stat.S_ISCHR(info.st_mode):
                return "device", info.st_rdev
    except (OSError, RuntimeError):
        pass
    # An identical path is still useful evidence of duplicated settings.
    return "path", port


def binding(data: bytes) -> tuple[str, tuple[str, str | int] | None]:
    """Keep driver metadata private and reject ambiguous status or fields."""
    ups.snapshot(data)
    values = {}
    for line in data.decode("utf-8").splitlines():
        key, _, value = line.partition(":")
        if key in KEYS:
            if key in values:
                raise ValueError("ambiguous driver metadata")
            values[key] = value.strip()
    driver = values.get("driver.name", "")
    if not ups.NAME.fullmatch(driver):
        raise ValueError("missing driver identity")
    if driver == "dummy-ups":
        return driver, None
    return driver, endpoint(values.get("driver.parameter.port", ""))


def scan(deadline: float) -> dict:
    """Read a bounded inventory and keep unavailable entries explicit."""
    names = ups.devices(ups.query(None, deadline=deadline))
    if not 1 <= len(names) <= MAX_DEVICES:
        raise ValueError("empty or oversized local inventory")
    result = {}
    for name in names:
        try:
            result[name] = binding(ups.query(name, deadline=deadline))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            result[name] = None
    return result


def inspect() -> dict:
    """Compare two inventories without inferring exclusive ownership."""
    deadline = time.monotonic() + BUDGET
    first = scan(deadline)
    second = scan(deadline)
    if first != second:
        raise ValueError("local inventory changed during observation")
    counts = Counter(item[1] for item in first.values() if item and item[1])
    rows = []
    for name, item in first.items():
        state = "unavailable"
        if item:
            driver, port = item
            state = "simulator" if driver == "dummy-ups" else "unknown_port"
            if port:
                state = "unresolved_path"
                if port[0] == "device":
                    state = "single_observed_mapping"
                if counts[port] > 1:
                    state = "duplicate_mapping"
        rows.append({"device": name, "state": state})
    complete = all(row["state"] == "single_observed_mapping" for row in rows)
    return {"schema": "ups-inventory-v1", "devices": rows,
            "result": "PASS" if complete else "REVIEW",
            "exclusive_ownership_verified": False}


def main() -> int:
    """Exit 0 for distinct serial mappings, 1 for review or failure."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dry-run", action="store_true",
                        help="Print limits without invoking upsc")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"seconds": BUDGET, "max_devices": MAX_DEVICES,
                          "rounds": 2, "command": ups.command(None)}))
        return 0
    try:
        report = inspect()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        logger.error("Local inventory unavailable ({})", type(exc).__name__)
        report = {"schema": "ups-inventory-v1", "result": "FAIL",
                  "exclusive_ownership_verified": False}
    print(json.dumps(report))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
