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
folder, no marker and no earlier SR-IOV settings. While a setup runs,
a typed record ``sriov-state.pending`` beside the marker keeps its
identifier and kind (first install or adoption), so an interrupted first
install can be finished with the same identifier. Every other mismatch
needs an administrator to review the node and run
``pve-toolkit-sriovctl state --adopt --confirm``.
"""

import json
import os
import re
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
PENDING_SCHEMA = "pve-toolkit/sriov-state-pending/1"
METHODS = ("first-install", "adopted")
MAX_FILE_BYTES = 4096
# A state identifier: 32 lowercase hex characters, optional line end.
ID_PATTERN = re.compile(r"[0-9a-f]{32}\n?")
GUIDANCE = (
    "Review the node read-only first: 'pve-toolkit-sriovctl status', "
    "'pve-toolkit-sriovctl preflight' and "
    "'journalctl -b -u pve-toolkit-sriov-restore'. Then, as root, run "
    "'pve-toolkit-sriovctl state --adopt --confirm'."
)


class StateReviewError(RuntimeError):
    """The SR-IOV state folder needs an administrator before any restore."""


def _unsafe(info: os.stat_result, path: Path, folder: bool) -> str | None:
    """Return why a folder or evidence file cannot be trusted, or None.

    It must be the expected kind (a link is never accepted), owned by
    root (the current user in tests) and not writable by group or others.
    """
    expected = stat.S_ISDIR if folder else stat.S_ISREG
    if not expected(info.st_mode):
        return f"{path} is not a plain {'folder' if folder else 'file'}"
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        return f"{path} must be owned by root and not writable by others"
    return None


def folder_problem(root: Path) -> str | None:
    """Return why a folder is unsafe, or None when it is fine or missing.

    ``observe`` decides what a missing state folder means.
    """
    try:
        info = root.lstat()
    except FileNotFoundError:
        return None
    return _unsafe(info, root, folder=True)


def _read_small(path: Path) -> str | None:
    """Read a small evidence file safely; None when it does not exist.

    The folder holding the file is checked first. The file is opened
    without following a link and without waiting (a named pipe would
    otherwise block forever), then checked before it is read.
    """
    problem = folder_problem(path.parent)
    if problem:
        raise ValueError(problem)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        problem = _unsafe(info, path, folder=False)
        if problem or info.st_size > MAX_FILE_BYTES:
            raise ValueError(problem or f"{path} is too large")
        return os.read(fd, MAX_FILE_BYTES).decode("ascii")
    finally:
        os.close(fd)


def _pending() -> Path:
    """Return the record of a setup run that has not finished yet."""
    return MARKER.with_name("sriov-state.pending")


def _read_id(path: Path) -> str | None:
    """Read an identifier file; it must hold 32 lowercase hex characters."""
    text = _read_small(path)
    if text is None:
        return None
    if not ID_PATTERN.fullmatch(text):
        raise ValueError(f"{path} does not hold a valid identifier")
    return text.strip()


def _read_record(path: Path, schema: str) -> dict | None:
    """Read the marker or the pending record; None when it is missing.

    Both are small JSON files with a schema name, a canonical identifier
    and the way the state was set up. Anything else raises ValueError.
    """
    text = _read_small(path)
    if text is None:
        return None
    data = json.loads(text)
    if (not isinstance(data, dict) or data.get("schema") != schema
            or data.get("method") not in METHODS
            or not isinstance(data.get("state_id"), str)
            or not ID_PATTERN.fullmatch(data["state_id"])):
        raise ValueError(f"{path} has unexpected content")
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
    if _read_id(root / ID_NAME) != marker["state_id"]:
        return ["the state folder does not match the marker (it was replaced "
                "or its identifier is missing)"]
    # A leftover record is only expected from a run that stopped right
    # after writing this same marker: same identifier and same kind.
    pending = _read_record(_pending(), PENDING_SCHEMA)
    if pending is not None and any(
            pending[key] != marker[key] for key in ("state_id", "method")):
        return ["a record of an unfinished setup does not match the marker"]
    return []


def _unmarked_reasons(folder: list[str] | None, root: Path) -> list[str]:
    """Find earlier SR-IOV data on a node that has no marker yet.

    An existing folder, even an empty one, is trusted only when the
    record of an unfinished first install proves this package made it.
    An interrupted explicit adoption must be repeated by the administrator.
    """
    reasons = []
    if _entries(CONFIG_DIR):
        reasons.append(f"{CONFIG_DIR} holds earlier settings, but no marker")
    # Always read the record, so a damaged one is never silently replaced.
    pending = _read_record(_pending(), PENDING_SCHEMA)
    if pending is None:
        if folder is not None:
            reasons.append("the state folder exists, but there is no marker "
                           "and no record of an unfinished first install")
    elif pending["method"] != "first-install":
        reasons.append("an adoption was interrupted; run it again")
    elif (set(folder or []) - {ID_NAME}
            or _read_id(root / ID_NAME) not in (None, pending["state_id"])):
        reasons.append("the state folder does not match the record of "
                       "the unfinished first install")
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
        marker = _read_record(MARKER, SCHEMA)
        folder = _entries(root)
        if marker is not None:
            reasons = _marker_reasons(marker, folder, root)
            return _report("review" if reasons else "initialized",
                           reasons, root)
        reasons = _unmarked_reasons(folder, root)
    except (OSError, ValueError) as exc:
        return _report("review", [f"cannot read the state evidence: {exc}"],
                       root)
    return _report("review" if reasons else "clean", reasons, root)


def _sync_dir(path: Path) -> None:
    """Flush a folder so that a new or removed entry survives power loss."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _make_dir(path: Path, mode: int) -> None:
    """Create one missing folder and flush its parent folder."""
    if path.exists():
        return
    os.mkdir(path, mode)
    os.chmod(path, mode)
    _sync_dir(path.parent)


def _drop_pending() -> None:
    """Remove the unfinished-setup record and flush its folder."""
    _pending().unlink(missing_ok=True)
    _sync_dir(_pending().parent)


def _create(root: Path, method: str) -> None:
    """Record the identifier in the folder and in the marker.

    Order matters so an interrupted run can be told apart from lost
    state: first the pending record outside the folder, then the folder
    and its identifier, then the marker, and last the record is removed.
    A repeated run reuses the identifier from the pending record, so any
    number of interruptions still ends in a matching pair.
    """
    pending = _read_record(_pending(), PENDING_SCHEMA)
    state_id = pending["state_id"] if pending else secrets.token_hex(16)
    record = {"schema": PENDING_SCHEMA, "state_id": state_id,
              "method": method}
    _make_dir(MARKER.parent, 0o755)
    if pending != record:
        atomic_write(_pending(), json.dumps(record) + "\n", mode=0o600)
    _make_dir(root, 0o700)
    atomic_write(root / ID_NAME, state_id + "\n", mode=0o600)
    content = {**record, "schema": SCHEMA,
               "created_at": datetime.now(timezone.utc).isoformat()}
    atomic_write(MARKER, json.dumps(content, indent=2) + "\n", mode=0o600)
    _drop_pending()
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
    elif _pending().exists():
        # A run stopped just after the marker was written; drop its record.
        _drop_pending()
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
