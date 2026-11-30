"""Small subprocess and file helpers used by the plugin."""

from __future__ import annotations

import os
import selectors
import signal
import time
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CommandResult:
    """Captured result from one command."""

    stdout: str
    stderr: str
    returncode: int


class CommandError(RuntimeError):
    """Raised when a command fails and check=True."""


def run(
    argv: list[str],
    *,
    check: bool = True,
    timeout: int = 15,
) -> CommandResult:
    """Run one command without invoking a host shell."""
    try:
        proc = subprocess.run(
            argv,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CommandError(f"Failed to run {' '.join(argv)}: {exc}") from exc
    result = CommandResult(proc.stdout, proc.stderr, proc.returncode)
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise CommandError(detail or f"Command failed: {' '.join(argv)}")
    return result



def _read_bounded_stdout(proc: subprocess.Popen, deadline: float, limit: int) -> bytes:
    """Read at most limit bytes before the fixed monotonic deadline."""
    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise TimeoutError('Native status capture timed out')
            chunk = os.read(proc.stdout.fileno(), min(65536, limit - len(data) + 1))
            if not chunk:
                return bytes(data)
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError('Native status capture exceeded limit')


def capture_observation(argv: list[str], *, timeout: float = 15,
                        limit: int = 65536) -> bytes:
    """Capture a fixed read-only command, discarding stderr and bounding stdout."""
    if not 0 < timeout <= 15 or not 0 < limit <= 65536:
        raise ValueError('Invalid observation capture limits')
    deadline = time.monotonic() + timeout
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        try:
            raw = _read_bounded_stdout(proc, deadline, limit)
            if proc.wait(timeout=max(0, deadline - time.monotonic())):
                raise CommandError('Native status command failed')
        except (OSError, ValueError, subprocess.TimeoutExpired):
            # The direct child has not been reaped by this function on these paths.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=2)
            raise
        if time.monotonic() >= deadline:
            raise TimeoutError('Native status capture timed out')
        return raw
    finally:
        proc.stdout.close()


def atomic_write(path: Path, content: str, mode: int = 0o644) -> None:
    """Replace a text file atomically while preserving a predictable mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
