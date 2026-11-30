"""Best-effort fixed metadata events through native syslog."""

from __future__ import annotations

import json
import syslog
from typing import Any

LEVELS = {"INFO": syslog.LOG_INFO, "WARN": syslog.LOG_WARNING,
          "ERROR": syslog.LOG_ERR}
EVENTS = frozenset({"cli.start", "cli.ok", "cli.error"})
STATUSES = frozenset({"ok", "error", "blocked"})


def _event_record(level: str, event: str, fields: dict[str, Any]) -> dict:
    """Allowlist metadata, never copy request or command context."""
    level = level if isinstance(level, str) and level in LEVELS else "INFO"
    event = event if isinstance(event, str) and event in EVENTS else "unknown"
    record = {"schema": "pve-toolkit/vnvme-event/1", "level": level,
              "event": event, "component": "engine"}
    status = fields.get("status")
    if isinstance(status, str) and status in STATUSES:
        record["status"] = status
    duration = fields.get("duration_ms")
    if type(duration) is int and 0 <= duration <= 86_400_000:
        record["duration_ms"] = duration
    return record


def log_event(level: str, event: str, **fields: Any) -> None:
    """Emit a native event without file fallback or CLI stdout changes."""
    record = _event_record(level, event, fields)
    try:
        syslog.syslog(LEVELS[record["level"]], json.dumps(record, sort_keys=True))
    except (OSError, RuntimeError):
        return
