"""Replay a bounded journal export without touching NUT or saved history."""

import argparse
import hashlib
import json
import re
import sys
from typing import BinaryIO

MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 4096
HEX = re.compile(r"[0-9a-f]{32}")
TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"
                    r"(?:@(?:[A-Za-z0-9.-]{1,253}|\[[0-9a-fA-F:.]+\])"
                    r"(?::[0-9]{1,5})?)?")


def messages(system: str) -> dict[str, str]:
    """Match exact configured system names, including host and port."""
    if not TARGET.fullmatch(system):
        raise ValueError("invalid system")
    return {
        f"UPS {system} on battery": "battery",
        f"UPS {system} on line power": "online",
        f"Communications with UPS {system} lost": "gap",
        f"UPS {system} is unavailable": "gap",
        f"UPS {system}: calibration in progress": "cal",
        f"UPS {system}: calibration finished": "endcal",
    }


def number(value: object) -> int:
    """Read microseconds without accepting fractional or signed values."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,18}", value):
        raise ValueError("invalid timestamp")
    return int(value)


def groups(stream: BinaryIO, system: str) -> dict:
    """Separate boots and service invocations, rejecting conflicting data."""
    labels = messages(system)
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or data.count(b"\n") > MAX_ROWS:
        raise ValueError("export too large")
    result = {}
    for index, line in enumerate(data.splitlines()):
        if index >= MAX_ROWS or len(line) > 65536:
            raise ValueError("export too large")
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError("invalid row")
        if (row.get("_SYSTEMD_UNIT") != "nut-monitor.service" or
                row.get("_COMM") != "upsmon"):
            continue
        kind = labels.get(row.get("MESSAGE"))
        if not kind:
            continue
        key = (row.get("_BOOT_ID"), row.get("_SYSTEMD_INVOCATION_ID"))
        if not all(isinstance(v, str) and HEX.fullmatch(v) for v in key):
            raise ValueError("missing identity")
        stamp = number(row.get("__MONOTONIC_TIMESTAMP"))
        event = (kind, number(row.get("__REALTIME_TIMESTAMP")))
        if result.setdefault(key, {}).setdefault(stamp, event) != event:
            raise ValueError("ambiguous transition")
    return result


def intervals(system: str, key: tuple, events: dict) -> list[dict]:
    """Pair observed transitions only within one service invocation."""
    result = []
    pending = None
    calibrating = False
    for stamp, (kind, wall) in sorted(events.items()):
        if kind in ("gap", "cal", "endcal"):
            if pending is not None:
                pending["status"] = "gap" if kind == "gap" else "calibration"
                pending = None
            if kind != "gap":
                calibrating = kind == "cal"
        elif kind == "battery" and not calibrating:
            if pending is not None:
                pending["status"] = "missing_return"
            identity = f"{system}/{key[0]}/{key[1]}/{stamp}"
            pending = {
                "id": hashlib.sha256(identity.encode()).hexdigest(),
                "start_us": wall, "elapsed_us": None, "status": "open",
            }
            result.append(pending)
            start = stamp
        elif kind == "online" and pending is not None:
            pending.update(status="paired", elapsed_us=stamp - start)
            pending = None
    return result


def replay(stream: BinaryIO, system: str) -> dict:
    """Return stable evidence without updating a database."""
    batches = groups(stream, system)
    rows = [row for key in sorted(batches)
            for row in intervals(system, key, batches[key])]
    rows.sort(key=lambda row: (row["start_us"], row["id"]))
    return {"schema": "ups-events-v1", "coverage": "unknown",
            "matched": sum(map(len, batches.values())), "events": rows}


def main() -> int:
    """Accept a finite journal export on stdin and redact input errors."""
    parser = argparse.ArgumentParser(
        description="Replay upsmon journal JSON lines on stdin, read only.",
        allow_abbrev=False)
    parser.add_argument("--system", required=True, help="Exact MONITOR name")
    parser.add_argument("--dry-run", action="store_true",
                        help="Check arguments without reading stdin")
    args = parser.parse_args()
    try:
        messages(args.system)
        if args.dry_run:
            result = {"dry_run": True, "max_bytes": MAX_BYTES,
                      "max_rows": MAX_ROWS}
        else:
            result = replay(sys.stdin.buffer, args.system)
    except (ValueError, TypeError, RecursionError, OSError):
        print("FAIL: invalid system or journal export", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
