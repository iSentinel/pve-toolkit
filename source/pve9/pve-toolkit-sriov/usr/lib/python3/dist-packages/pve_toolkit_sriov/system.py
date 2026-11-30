"""
Low-level helpers for running shell commands and reading sysfs files.

All other modules import from here instead of calling subprocess directly.
This keeps command execution in one place and makes testing easier.
"""

import subprocess
import tempfile
import os
from pathlib import Path

from loguru import logger

from .audit import write_event


class CommandError(Exception):
    """Raised when a shell command exits with a non-zero return code."""


def run(
    cmd: list[str],
    *,
    check: bool = True,
    capture: bool = True,
    timeout: int = 300,
) -> subprocess.CompletedProcess:
    """Run a shell command and return the result.

    Args:
        cmd:     Command and arguments as a list,
                 e.g. ["ip", "link", "show"].
        check:   If True, raise CommandError when the command fails.
        capture: If True, capture stdout/stderr instead of printing them.
        timeout: Maximum command duration in seconds.

    Raises:
        CommandError: When the command fails or exceeds the timeout.
    """
    if not isinstance(cmd, (list, tuple)) or not cmd or any(not isinstance(part, str) or "\x00" in part for part in cmd) or not cmd[0].strip():
        raise CommandError("Command must contain a non-empty program and valid string arguments")
    logger.debug("Running: {}", " ".join(cmd))
    try:
        result = subprocess.run(
            cmd, capture_output=capture, text=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _raise_command_crash(cmd, exc)
    if check and result.returncode != 0:
        _raise_command_failure(cmd, result)
    return result



def _raise_command_crash(cmd: list[str], exc: Exception) -> None:
    """Record and raise a command launch or timeout failure."""
    message = f"Could not run command: {' '.join(cmd)}\n{exc}"
    write_event(
        "ERROR", "command.crash", message, command=cmd,
        exception=type(exc).__name__,
    )
    raise CommandError(message) from exc


def _raise_command_failure(
    cmd: list[str], result: subprocess.CompletedProcess
) -> None:
    """Record and raise one non-zero command result."""
    details = _failure_output(result)
    suffix = f"\n{details}" if details else ""
    message = (
        f"Command failed (exit {result.returncode}): "
        f"{' '.join(cmd)}{suffix}"
    )
    write_event(
        "ERROR", "command.failed", message, command=cmd,
        exit_code=result.returncode,
    )
    raise CommandError(message)

def _failure_output(result: subprocess.CompletedProcess) -> str:
    """Return useful captured output for a failed command."""
    output = []
    for value in (result.stderr, result.stdout):
        text = value.strip() if isinstance(value, str) else ""
        if text and text not in output:
            output.append(text)
    return "\n".join(output)


def read_sysfs(path: str | Path) -> str | None:
    """
    Read a single-line value from a sysfs file.

    Args:
        path: Full path to the sysfs file, e.g.
              /sys/class/net/ens1f0/device/sriov_numvfs

    Returns:
        File content stripped of whitespace, or None if the file
        does not exist.
    """
    p = Path(path)
    if not p.exists():
        return None
    return p.read_text().strip()


def write_sysfs(path: str | Path, value: str) -> None:
    """
    Write a value to a sysfs file.

    Args:
        path:  Full path to the sysfs file.
        value: String value to write, e.g. "16".

    Raises:
        OSError: If the write fails (e.g. the kernel rejected the value).
    """
    logger.debug("Writing '{}' to {}", value, path)
    Path(path).write_text(value)


def atomic_write(path: str | Path, content: str, mode: int = 0o644) -> None:
    """Replace a text file without exposing a partly written file.

    The temporary file is created beside the target. This allows the final
    rename to remain an atomic filesystem operation.

    Args:
        path: File that should receive the new content.
        content: Complete UTF-8 text to write.
        mode: Unix permission bits for the finished file.

    Raises:
        OSError: If the temporary file cannot be written or replaced.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=target.parent,
        prefix=f".{target.name}.",
        text=True,
    )
    temporary = Path(temporary_name)
    try:
        with open(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(mode)
        temporary.replace(target)
        fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        temporary.unlink(missing_ok=True)


def path_is_symlink(path: str | Path) -> bool:
    """
    Return True if the path exists and is a symbolic link.

    Args:
        path: Filesystem path to check.
    """
    return Path(path).is_symlink()


def path_exists(path: str | Path) -> bool:
    """
    Return True if the path exists (file, directory, or symlink).

    Args:
        path: Filesystem path to check.
    """
    return Path(path).exists()
