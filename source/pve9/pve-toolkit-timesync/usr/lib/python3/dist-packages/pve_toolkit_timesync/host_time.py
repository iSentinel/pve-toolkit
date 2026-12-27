"""Inspect and configure the Proxmox host chrony service."""

from __future__ import annotations

import fcntl
import re
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .system import CommandError, atomic_write, run

CHRONY_MAIN = Path("/etc/chrony/chrony.conf")
CHRONY_DROPIN = Path("/etc/chrony/conf.d/pve-toolkit-timesync.conf")
# Not in the folder of the service, which goes away when the service stops.
CHANGE_LOCK = Path("/run/pve-toolkit-timesync-host.lock")
_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,252}$")
# The answers that say yes or no: exit code and printed word. "systemctl
# is-active" ends with 3 for a stopped service and with 4 for a service that
# does not exist. Every other answer says nothing about the clock.
SERVICE_ANSWERS = {
    **{(0, word): True for word in ("active", "reloading", "refreshing")},
    **{(code, word): False for code in (3, 4)
       for word in ("inactive", "failed", "activating", "deactivating")}}
SYNC_ANSWERS = {(0, "yes"): True, (0, "no"): False}


def inspect_host() -> dict:
    """Return host time synchronization state without changing it.

    A signal that could not be read is None. "observation_errors" then tells
    the reason, so that nobody takes it for a stopped service or a wrong clock.
    """
    tracking, _ = _command_text(["chronyc", "tracking"])
    sources, sources_read = _command_text(["chronyc", "-n", "sources"])
    source_rows = _source_rows(sources)
    active, active_error = _chrony_active()
    synced, synced_error = _yes_or_no(
        ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
        SYNC_ANSWERS)
    errors = {"chrony_active": active_error, "ntp_synchronized": synced_error}
    # A stopped chrony has no sources to report, so that is not an error.
    if active is not False and not sources_read:
        errors["source_health"] = sources
    return {
        "chrony_installed": shutil.which("chronyc") is not None,
        "chrony_active": active,
        "ntp_synchronized": synced,
        "observation_errors": {key: text for key, text in errors.items() if text},
        "tracking": tracking,
        "sources_text": sources,
        "tracking_fields": _tracking_fields(tracking),
        "sources": source_rows,
        "source_health": _source_health(source_rows),
        "managed_sources": read_managed_sources(),
        "dropin_supported": _dropin_supported(),
    }


def read_managed_sources() -> list[str]:
    """Read only sources created by this plugin."""
    if not CHRONY_DROPIN.exists():
        return []
    result = []
    for line in CHRONY_DROPIN.read_text(encoding="utf-8").splitlines():
        fields = line.strip().split()
        if len(fields) >= 2 and fields[0] in {"server", "pool"}:
            result.append(fields[1])
    return result


def configure_sources(sources: list[str], prefer_first: bool) -> dict:
    """Write isolated chrony source lines and restart chrony.

    If chrony does not start with them, the earlier lines come back.
    """
    clean = _validate_sources(sources)
    if not shutil.which("chronyc"):
        raise RuntimeError("chrony is not installed on this Proxmox node.")
    if not _dropin_supported():
        raise RuntimeError(
            "chrony.conf does not enable /etc/chrony/conf.d. "
            "Add 'confdir /etc/chrony/conf.d' before using managed sources."
        )
    content = _render_sources(clean, prefer_first)
    with _single_change():
        previous = _dropin_text()
        atomic_write(CHRONY_DROPIN, content)
        try:
            _restart_chrony()
        except RuntimeError as exc:
            raise RuntimeError(f"{exc} {_restore_sources(content, previous)}") from exc
        return inspect_host()


@contextmanager
def _single_change() -> Iterator[None]:
    """Refuse a second change of the sources until the first one has ended.

    The lock covers the whole change with its possible way back, for all
    processes of the Toolkit on this node. An editor does not know the lock.
    """
    with CHANGE_LOCK.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                "Another change of the time sources is still running on this "
                "node. Nothing was changed. Try again in a minute."
            ) from exc
        yield


def _dropin_text() -> str | None:
    """Return the saved source lines, or None if the file does not exist."""
    try:
        return CHRONY_DROPIN.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def _restore_sources(written: str, previous: str | None) -> str:
    """Put the earlier sources back and say in one sentence how it ended.

    The file stays as it is if it was changed with an editor meanwhile. A
    change in the moment between this check and the write would be lost.
    """
    try:
        if _dropin_text() != written:
            return "The source file was changed meanwhile and was not restored."
        if previous is None:
            CHRONY_DROPIN.unlink()
        else:
            atomic_write(CHRONY_DROPIN, previous)
    except OSError as exc:
        return f"The previous sources could not be restored: {exc}"
    try:
        _restart_chrony()
    except RuntimeError:
        return "The previous sources are back, but chrony still does not start."
    return "The previous sources are back and chrony runs with them."


def _validate_sources(sources: list[str]) -> list[str]:
    if not isinstance(sources, list):
        raise ValueError("sources must be an array")
    clean = []
    for value in sources:
        item = str(value).strip()
        if not item:
            continue
        if not _HOST_RE.fullmatch(item):
            raise ValueError(f"Invalid NTP source: {item}")
        if item not in clean:
            clean.append(item)
    if len(clean) > 16:
        raise ValueError("At most 16 managed NTP sources are allowed.")
    return clean


def _render_sources(sources: list[str], prefer_first: bool) -> str:
    lines = ["# Managed by pve-toolkit-timesync. Do not edit manually."]
    for index, source in enumerate(sources):
        options = "iburst"
        if prefer_first and index == 0:
            options += " prefer"
        lines.append(f"server {source} {options}")
    lines.append("")
    return "\n".join(lines)


def _dropin_supported() -> bool:
    try:
        text = CHRONY_MAIN.read_text(encoding="utf-8")
    except OSError:
        return False
    patterns = (
        r"(?m)^\s*confdir\s+/etc/chrony/conf\.d\s*$",
        r"(?m)^\s*include\s+/etc/chrony/conf\.d/\*\.conf\s*$",
    )
    return any(re.search(pattern, text) for pattern in patterns)


def _restart_chrony() -> None:
    for service in ("chrony", "chronyd"):
        result = run(["systemctl", "restart", service], check=False, timeout=30)
        if result.returncode == 0:
            return
    raise RuntimeError("Failed to restart chrony/chronyd.")


def _yes_or_no(argv: list[str],
               answers: dict[tuple[int, str], bool]) -> tuple[bool | None, str]:
    """Ask one command. Return its answer, or None and the reason."""
    try:
        result = run(argv, check=False, timeout=5)
    except CommandError as exc:
        return None, str(exc)
    word = result.stdout.strip().lower()
    answer = answers.get((result.returncode, word))
    if answer is None:
        detail = result.stderr.strip() or repr(word)
        return None, (f"{argv[0]} ended with code {result.returncode}: "
                      f"{detail[:200]}")
    return answer, ""


def _chrony_active() -> tuple[bool | None, str]:
    """Tell whether chrony runs under one of its two service names."""
    result = False, ""
    for name in ("chrony", "chronyd"):
        active, error = _yes_or_no(["systemctl", "is-active", name],
                                   SERVICE_ANSWERS)
        if active:
            return True, ""
        if active is None:
            result = None, error
    return result


def _command_text(argv: list[str]) -> tuple[str, bool]:
    """Return the output or the error of a command, and whether it worked."""
    try:
        return run(argv, timeout=8).stdout.strip(), True
    except CommandError as exc:
        return str(exc), False


def _tracking_fields(text: str) -> dict[str, str]:
    fields = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip().lower().replace(" ", "_")] = value.strip()
    return fields



def _source_health(rows: list[dict[str, str]]) -> dict[str, object]:
    """Summarize Chrony source states for UI diagnostics."""
    selected = [row["name"] for row in rows if row.get("state", "").endswith("*")]
    unusable = [row["name"] for row in rows if row.get("state", "").endswith("?")]
    suspect = [row["name"] for row in rows if row.get("state", "").endswith(("x", "~"))]
    return {
        "selected": selected[0] if selected else "",
        "unusable": unusable,
        "suspect": suspect,
        "total": len(rows),
        "usable": max(0, len(rows) - len(unusable) - len(suspect)),
    }

def _source_rows(text: str) -> list[dict[str, str]]:
    rows = []
    for line in text.splitlines():
        match = re.match(r"^([\^=#~][*+\-?x~])\s+(\S+)\s+(.*)$", line.strip())
        if match:
            rows.append({
                "state": match.group(1),
                "name": match.group(2),
                "details": match.group(3),
            })
    return rows
