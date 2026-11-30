"""Ephemeral reboot-required state for the current host boot."""

import json
import os
import stat
from pathlib import Path

from .system import atomic_write

RECOVERY_MARKER = Path("/var/lib/pve-toolkit-sriov/manual-recovery.json")

MAX_MARKER_BYTES = 64 * 1024

REBOOT_MARKER = Path("/run/pve-toolkit-sriov/reboot-required.json")


def mark_reboot_required(reason: str, source: str) -> None:
    """Remember a reboot requirement until the next host boot."""
    current = _ephemeral_state()
    reasons = list(current["reasons"])
    entry = {"reason": reason.strip(), "source": source.strip()}
    if entry["reason"] and entry not in reasons:
        reasons.append(entry)
    payload = {"required": True, "reasons": reasons}
    atomic_write(REBOOT_MARKER, json.dumps(payload, indent=2) + "\n", mode=0o600)


def reboot_state() -> dict:
    """Return reboot state recorded during the current boot."""
    recovery = manual_recovery_state()
    if recovery["required"]:
        return {"required": True, "manual_recovery_required": True, "reasons": recovery["reasons"]}
    return _ephemeral_state()


def marker_presence(path: Path) -> str:
    """Observe existence without following the final symbolic link."""
    try:
        path.lstat()
        return "present"
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unknown"


def _read_marker(path: Path) -> dict:
    """Bound private marker reads and refuse special files."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077
                or info.st_size > MAX_MARKER_BYTES):
            raise ValueError("Unsafe marker")
        raw = stream.read(MAX_MARKER_BYTES + 1)
    if len(raw) > MAX_MARKER_BYTES:
        raise ValueError("Marker size exceeded")
    data = json.loads(raw)
    reasons = data.get("reasons") if isinstance(data, dict) else None
    if (not isinstance(reasons, list) or data.get("required") is not True
            or len(reasons) > 128 or not all(
                isinstance(item, dict) and all(
                    isinstance(item.get(key), str) and len(item[key]) <= 4096
                    for key in ("reason", "source")) for item in reasons)):
        raise ValueError("Invalid marker")
    return {"required": True, "reasons": reasons}


def _ephemeral_state() -> dict:
    """Never treat an unsafe reboot marker as absent."""
    if marker_presence(REBOOT_MARKER) == "absent":
        return {"required": False, "reasons": []}
    try:
        return _read_marker(REBOOT_MARKER)
    except (OSError, ValueError, RecursionError):
        return {"required": True, "reasons": [{"source": "marker-observation",
                "reason": "Reboot marker unavailable; review retained state."}]}


def acknowledge_recovery(confirmation: str) -> dict:
    """Retain both recovery markers until independent release is qualified."""
    raise ValueError("Recovery acknowledgement held; markers retained")


def clear_reboot_required() -> None:
    """Keep protective evidence until independent recovery is qualified."""
    raise RuntimeError("Reboot marker release is held")


def mark_manual_recovery(reason: str) -> None:
    """Persist a partial restore failure across reboots; never clear automatically."""
    atomic_write(RECOVERY_MARKER, json.dumps({"required": True, "reasons": [
        {"source": "snapshot-restore-manual-recovery", "reason": "Manual recovery required; do not reboot until boot files and derived images are repaired. " + reason}
    ]}, indent=2)+"\n", mode=0o600)


def manual_recovery_state() -> dict:
    """Return bounded recovery metadata without exposing retained contents."""
    from .backups import BACKUP_DIR, transaction_completion_observation
    intent = marker_presence(BACKUP_DIR / "restore-intent.json")
    if (intent != "absent"
            or transaction_completion_observation()["state"] != "clear"):
        return {"required": True, "restore_allowed": False, "reasons": [{
            "source": "snapshot-restore-interrupted",
            "reason": "Restore intent or transaction completion unconfirmed; do not reboot."}]}
    if marker_presence(RECOVERY_MARKER) == "absent":
        return {"required": False, "restore_allowed": True, "reasons": []}
    try:
        _read_marker(RECOVERY_MARKER)
        allowed = True
    except (OSError, ValueError, RecursionError):
        allowed = False
    return {"required": True, "restore_allowed": allowed, "reasons": [{
        "source": "manual-recovery",
        "reason": "Manual recovery evidence retained; do not reboot."}]}
