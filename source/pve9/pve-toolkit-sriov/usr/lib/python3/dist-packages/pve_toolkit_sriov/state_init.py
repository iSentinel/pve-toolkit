"""Decide whether the SR-IOV state folder may be trusted.

Jobs, backups and recovery notes live in /var/lib/pve-toolkit-sriov.
Restore must not run on a node where that folder was lost or replaced,
because the missing notes may describe unfinished work.

The package therefore keeps two matching pieces of evidence:

* ``state-id`` inside the state folder, holding a random identifier;
* a marker file outside the folder (``/etc/pve-toolkit/sriov-state.json``)
  holding the same identifier. Package purge and SR-IOV backup restore
  do not touch this file.

The folder is created automatically only on a clean first install: no
folder, no marker and no earlier SR-IOV settings. Every other mismatch
needs an administrator to review the node and run
``pve-toolkit-sriovctl state --adopt --confirm``.
"""

import json
import os
import secrets
import stat
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

from .system import atomic_write

STATE_ROOT = Path("/var/lib/pve-toolkit-sriov")
ID_NAME = "state-id"
MARKER = Path("/etc/pve-toolkit/sriov-state.json")
CONFIG_DIR = Path("/etc/pve-toolkit-sriov")
SCHEMA = "pve-toolkit/sriov-state/1"
MAX_FILE_BYTES = 4096
GUIDANCE = (
    "Review the node read-only first: 'pve-toolkit-sriovctl status', "
    "'pve-toolkit-sriovctl preflight' and "
    "'journalctl -b -u pve-toolkit-sriov-restore'. Then, as root, run "
    "'pve-toolkit-sriovctl state --adopt --confirm'."
)


class StateReviewError(RuntimeError):
    """The SR-IOV state folder needs an administrator before any restore."""


def folder_problem(root: Path) -> str | None:
    """Return why the state folder is unsafe, or None when it is fine.

    A missing folder is not a problem here; ``observe`` decides what a
    missing folder means.
    """
    try:
        info = root.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return f"{root} is not a plain folder"
    # Only the owner (root on a real node) may write to the folder.
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        return f"{root} must be owned by root and not writable by others"
    return None


def _read_small(path: Path) -> str | None:
    """Read a small regular file without following a link.

    Returns None when the file does not exist.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
            raise ValueError(f"{path} is not a small plain file")
        return os.read(fd, MAX_FILE_BYTES).decode("ascii")
    finally:
        os.close(fd)


def _read_marker() -> dict | None:
    """Return the marker content, None when missing, or raise ValueError."""
    text = _read_small(MARKER)
    if text is None:
        return None
    data = json.loads(text)
    if (not isinstance(data, dict) or data.get("schema") != SCHEMA
            or not isinstance(data.get("state_id"), str)):
        raise ValueError(f"{MARKER} has unexpected content")
    return data


def _entries(path: Path) -> list[str] | None:
    """List folder entry names, or None when the folder does not exist."""
    try:
        return sorted(os.listdir(path))
    except FileNotFoundError:
        return None


def _report(state: str, reasons: list[str], root: Path) -> dict:
    """Build the JSON-ready answer shared by every state command."""
    report = {"state": state, "reasons": reasons,
              "state_folder": str(root), "marker": str(MARKER)}
    if state in {"review", "unsafe"}:
        report["guidance"] = GUIDANCE
    return report


def _marker_reasons(marker: dict, folder: list[str] | None,
                    root: Path) -> list[str]:
    """Compare an existing marker with the folder; empty list means match."""
    if folder is None:
        return ["the state folder is missing, but the marker says it was set up"]
    state_id = _read_small(root / ID_NAME)
    if state_id is None or state_id.strip() != marker["state_id"]:
        return ["the state folder does not match the marker (it was replaced "
                "or its identifier is missing)"]
    return []


def _unmarked_reasons(folder: list[str] | None) -> list[str]:
    """Find earlier SR-IOV data on a node that has no marker yet."""
    reasons = []
    # Only our own identifier file may exist: it is left by an interrupted
    # first install, which is safe to finish.
    if folder and set(folder) - {ID_NAME}:
        reasons.append("the state folder holds earlier data, but no marker")
    if _entries(CONFIG_DIR):
        reasons.append(f"{CONFIG_DIR} holds earlier settings, but no marker")
    return reasons


def observe(root: Path | None = None) -> dict:
    """Classify the state folder without changing anything.

    States: ``initialized`` (marker and folder match), ``clean`` (nothing
    from an earlier install), ``review`` (an administrator must decide)
    and ``unsafe`` (the folder itself is not trustworthy).
    """
    root = Path(root or STATE_ROOT)
    problem = folder_problem(root)
    if problem:
        return _report("unsafe", [problem], root)
    try:
        marker = _read_marker()
        folder = _entries(root)
        if marker is not None:
            reasons = _marker_reasons(marker, folder, root)
            return _report("review" if reasons else "initialized",
                           reasons, root)
        reasons = _unmarked_reasons(folder)
    except (OSError, ValueError) as exc:
        return _report("review", [f"cannot read the state evidence: {exc}"],
                       root)
    return _report("review" if reasons else "clean", reasons, root)


def _create(root: Path, method: str) -> None:
    """Create the folder if needed, then write the identifier and marker.

    The marker is written last, so an interrupted run leaves only the
    identifier file, which a later run may finish.
    """
    if not root.exists():
        os.mkdir(root, 0o700)
        os.chmod(root, 0o700)
    state_id = secrets.token_hex(16)
    atomic_write(root / ID_NAME, state_id + "\n", mode=0o600)
    content = {"schema": SCHEMA, "state_id": state_id, "method": method,
               "created_at": datetime.now(timezone.utc).isoformat()}
    atomic_write(MARKER, json.dumps(content, indent=2) + "\n", mode=0o600)
    logger.info("SR-IOV state folder recorded ({})", method)


def initialize(root: Path | None = None) -> dict:
    """Set up the state folder on a clean first install only.

    Used by the package install script. An initialized node is left
    alone, a node that needs review is reported but not changed, and an
    unsafe folder raises ``StateReviewError`` so the install stops.
    """
    root = Path(root or STATE_ROOT)
    report = observe(root)
    if report["state"] == "unsafe":
        raise StateReviewError("; ".join(report["reasons"]))
    if report["state"] == "clean":
        _create(root, "first-install")
        return observe(root)
    if report["state"] == "review":
        logger.warning("SR-IOV state needs review: {}",
                       "; ".join(report["reasons"]))
    return report


def adopt(root: Path | None = None) -> dict:
    """Record an administrator's decision to trust the current state.

    Call only after a read-only review of the node. An unsafe folder is
    still refused, because it must be fixed by hand first.
    """
    root = Path(root or STATE_ROOT)
    report = observe(root)
    if report["state"] == "unsafe":
        raise StateReviewError("; ".join(report["reasons"]))
    if report["state"] != "initialized":
        _create(root, "adopted")
    return observe(root)


def require_initialized(root: Path | None = None) -> None:
    """Refuse restore and new jobs until the state folder is trusted."""
    report = observe(root)
    if report["state"] != "initialized":
        reasons = "; ".join(report["reasons"]) or "it was never set up"
        raise StateReviewError(
            f"SR-IOV state folder needs review: {reasons}. {GUIDANCE}")
