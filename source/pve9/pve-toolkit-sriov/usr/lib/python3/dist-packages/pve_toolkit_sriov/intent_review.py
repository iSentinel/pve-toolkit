"""Show and release the note of an SR-IOV change that did not finish.

A change started by root on the node, or the restore at boot, leaves a note
while it runs. When it is interrupted, the note stays and every later change
is refused. An administrator reviews the node and then releases the note.
Notes of jobs started in the web interface are never released here.
"""

import os
from datetime import datetime, timezone

from . import jobs, writer_lock
from .audit import write_event
from .restore_status import restore_attention

ACTIONS = ("restore-all", "adapter-apply")
RELEASE = "pve-toolkit-sriovctl recovery --release --confirm"
RESTORE = "systemctl restart pve-toolkit-sriov-restore"


def _retained_action() -> str | None:
    """Return the operation named by the note, or None without a note."""
    marker = writer_lock.PUBLICATION_MARKER
    if not os.path.lexists(marker):
        return None
    for action in ACTIONS:
        try:
            jobs._intent_identity(marker, f"root-local:{action}\n".encode("ascii"))
            return action
        except (OSError, RuntimeError):
            continue
    return "unknown"


def _created() -> str:
    """Return the time of the note in UTC."""
    info = writer_lock.PUBLICATION_MARKER.lstat()
    return datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()


def observe() -> dict:
    """Describe the note and the adapters without changing anything."""
    action = _retained_action()
    report = {"held": action is not None, "operation": action,
              "restore": restore_attention([])}
    if action is None:
        report["next_step"] = "No unfinished change is recorded."
        return report
    report["created_at"] = _created()
    if action in ACTIONS:
        report["next_step"] = (
            "Compare the adapters with their saved settings. "
            f"Then run '{RELEASE}' and '{RESTORE}'.")
    else:
        report["next_step"] = (
            "The note belongs to a job of the web interface or cannot be "
            "read. No command releases it. See how the change ended under "
            "Change jobs and with 'journalctl -u pve-toolkit-sriovd'.")
    return report


def release() -> dict:
    """Remove a reviewed note of a root-local change or boot restore."""
    with writer_lock.mutation_lock(allow_retained=True):
        action = _retained_action()
        if action is None:
            return {"ok": True, "released": None,
                    "next_step": "No unfinished change is recorded."}
        if action not in ACTIONS:
            raise RuntimeError("Only a note of a root-local change can be released")
        jobs.require_no_unresolved_work()
        write_event("WARNING", "recovery.release",
                    "Unfinished SR-IOV change released after review",
                    operation=action, created_at=_created(), source="cli")
        jobs._finish_intent(writer_lock.PUBLICATION_MARKER)
    return {"ok": True, "released": action, "next_step": f"Run '{RESTORE}'."}
