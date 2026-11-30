"""Minimal Time Sync lifecycle events through native process logging."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from typing import Any, Iterator

from loguru import logger

_EVENTS = {"host.configure", "vms.inspect-all", "vm.inspect", "vm.configure", "vm.disable"}


def event(level: str, event_name: str, **fields: Any) -> None:
    """Emit fixed lifecycle metadata only, never request or exception content."""
    if event_name not in _EVENTS or level not in {"INFO", "ERROR"}:
        return
    record = {"schema": "pve-toolkit/timesync-event/1", "action": event_name}
    for key, allowed in (("phase", {"start", "complete"}),
                         ("status", {"started", "success", "failed"})):
        value = fields.get(key)
        if isinstance(value, str) and value in allowed:
            record[key] = value
    duration = fields.get("duration_ms")
    if type(duration) in (int, float) and 0 <= duration <= 86400000:
        record["duration_ms"] = duration
    try:
        logger.log(level, "{}", json.dumps(record, sort_keys=True, allow_nan=False))
    except Exception:  # Logging must not change the operation outcome.
        return


@contextmanager
def operation(event_name: str, **fields: Any) -> Iterator[dict[str, Any]]:
    """Emit start and terminal status without copying caller details to logs."""
    started = time.monotonic()
    context = dict(fields)
    event("INFO", event_name, phase="start", status="started")
    try:
        yield context
    except Exception:
        event("ERROR", event_name, phase="complete", status="failed",
              duration_ms=round((time.monotonic() - started) * 1000, 3))
        raise
    event("INFO", event_name, phase="complete", status="success",
          duration_ms=round((time.monotonic() - started) * 1000, 3))
