"""Metadata-only SR-IOV lifecycle events for native service logging."""

import json
from typing import Any

from loguru import logger

EVENT_SCHEMA = "pve-toolkit/sriov-event/1"
EVENT_ACTIONS = frozenset({
    "api.unhandled", "command.crash", "command.failed", "mutation.queued",
    "mutation.start", "mutation.complete", "mutation.failed",
    "preflight.failed-checks", "restore.applied", "restore.verified",
    "restore.retry", "restore.failed", "restore.udev-settle", "vm-vf.applied",
    "state.forget", "recovery.release",
})
EVENT_LEVELS = frozenset({"INFO", "WARNING", "ERROR"})
EVENT_STATUSES = frozenset({"queued", "running", "success", "failed"})


def _event_record(level: str, action: str, fields: dict[str, Any]) -> dict:
    """Build a bounded record using only closed-set metadata and duration."""
    record = {
        "schema": EVENT_SCHEMA,
        "level": level if type(level) is str and level in EVENT_LEVELS else "INFO",
        "action": action if type(action) is str and action in EVENT_ACTIONS else "unknown",
    }
    status = fields.get("status")
    if type(status) is str and status in EVENT_STATUSES:
        record["status"] = status
    duration = fields.get("duration_ms")
    if type(duration) is int and 0 <= duration <= 86_400_000:
        record["duration_ms"] = duration
    return record


def write_event(level: str, action: str, message: str = "", **fields: Any) -> None:
    """Emit fixed metadata, never copying arbitrary messages or request fields.

    Diagnostics remain fail-open; protective state is stored independently.
    The legacy message argument is accepted but deliberately not emitted.
    """
    try:
        record = _event_record(level, action, fields)
        logger.log(record["level"], "{}", json.dumps(record, separators=(",", ":")))
    except Exception:  # Logging failure must not alter a recovery outcome.
        return
