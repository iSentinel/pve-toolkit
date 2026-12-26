"""Read local UPS history through a caller-supplied permission check."""

import json
import math
import re
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import ups_database, ups_timeline
from . import ups_history as history
from . import ups_observation as ups

NODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}")
WINDOW = 120
MAX_BYTES = 128 * 1024


def validate_sample(row: dict, device: str) -> None:
    """Reject foreign sources, inconsistent flags and unexpected fields."""
    stamp = datetime.fromisoformat(row["time"])
    if (stamp.tzinfo != timezone.utc
            or stamp.isoformat(timespec="microseconds") != row["time"]):
        raise ValueError("noncanonical observation time")
    if row["source"] != f"nut:{device}":
        raise ValueError("history does not match the local device")
    sample = row["snapshot"]
    reason = row["error"]
    if sample is None:
        if reason is not None and reason not in history.DRIVER_ERRORS:
            raise ValueError("unexpected failure reason")
        return
    if reason is not None or not isinstance(sample, dict):
        raise ValueError("invalid reading")
    flags = sample["flags"]
    if not isinstance(flags, list) or not 1 <= len(flags) <= ups.MAX_FLAGS:
        raise ValueError("invalid flags")
    if any(not isinstance(flag, str) or not ups.FLAG.fullmatch(flag)
           for flag in flags):
        raise ValueError("invalid flag")
    expected = ups.snapshot(("ups.status: " + " ".join(flags)).encode())
    for field, maximum in ups.METRICS.values():
        value = sample.get(field)
        if value is not None and (
            type(value) not in (float, int) or not math.isfinite(value)
            or not 0 <= value <= maximum
        ):
            raise ValueError("invalid measurement")
        expected[field] = value
    if expected != sample:
        raise ValueError("inconsistent UPS snapshot")
    row["snapshot"] = expected


@dataclass(frozen=True)
class LocalReader:
    """Bind a trusted node and file inventory to a request-scoped ACL check."""

    node: str
    inventory: Mapping[str, Path]
    permitted: Callable[[str, str], bool]

    def authorize(self, node: str) -> None:
        """Ask the authenticated host for this caller's node permission."""
        if node != self.node or not NODE.fullmatch(node):
            raise PermissionError("local node required")
        if self.permitted(f"/nodes/{node}", "Sys.Audit") is not True:
            raise PermissionError("node audit privilege required")

    def read(self, node: str, device: str) -> dict:
        """Read a bounded local window and recheck access before returning."""
        self.authorize(node)
        if not ups.NAME.fullmatch(device) or device not in self.inventory:
            raise ValueError("unknown local device")
        result = read_window(self.inventory[device], node, device)
        self.authorize(node)
        return result


def read_window(path: Path, node: str, device: str,
                limit: int = WINDOW, busy: float = 2.0) -> dict:
    """Read a trusted local file. The native caller checks the node ACL.

    busy is how many seconds to wait while another process writes.
    """
    with closing(ups_database.connect(path, False, busy=busy)) as db:
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8192)
        db.execute("BEGIN")
        rows = ups_timeline.timeline(db, min(limit, WINDOW))
        owner = history.owner_findings(db)
    if not rows:
        raise ValueError("no UPS history")
    if "owner_unconfirmed" in owner:
        # The collector may be in the middle of a normal check.
        owner[owner.index("owner_unconfirmed")] = history.pending_finding(
            path, busy)
    for row in rows:
        validate_sample(row, device)
    result = ups_timeline.report(rows, datetime.now(timezone.utc), owner)
    result["node"] = node
    if len(json.dumps(result, allow_nan=False)) > MAX_BYTES:
        raise ValueError("UPS report exceeds response limit")
    return result
