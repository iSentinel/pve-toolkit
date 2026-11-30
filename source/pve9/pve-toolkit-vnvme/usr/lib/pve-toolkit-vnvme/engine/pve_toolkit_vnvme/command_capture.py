"""Bounded capture for local Virtual NVMe commands on Linux."""
from __future__ import annotations

import os
import selectors
import signal
import subprocess
import time

MAX_OUTPUT = 2 * 1024 * 1024


class CaptureError(RuntimeError):
    """No complete command response is available."""


class CleanupUncertain(CaptureError):
    """The owned process group could not be safely signalled or reaped."""


def _exited(proc: subprocess.Popen) -> bool:
    """Observe the child without releasing its PID for reuse."""
    if proc.returncode is not None:
        raise CleanupUncertain('Command leader was already reaped')
    try:
        return os.waitid(os.P_PID, proc.pid,
                         os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except OSError as exc:
        raise CleanupUncertain('Command leader identity unavailable') from exc


def _signal_group(proc: subprocess.Popen) -> None:
    """Signal the owned original group before releasing the leader PID."""
    _exited(proc)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError as exc:
        raise CleanupUncertain('Unable to signal command group') from exc


def _cleanup(proc: subprocess.Popen) -> None:
    """Bound direct-child reaping; do not assert full descendant containment."""
    _signal_group(proc)
    try:
        proc.wait(timeout=1)
    except subprocess.TimeoutExpired as exc:
        raise CleanupUncertain('Command leader did not exit') from exc


def _drain(selector: selectors.BaseSelector, output: dict,
           remaining: float, limit: int) -> None:
    """Drain both pipes in bounded chunks without line buffering."""
    for key, _ in selector.select(min(remaining, 0.1)):
        budget = limit - sum(map(len, output.values()))
        try:
            block = os.read(key.fd, min(65536, budget + 1))
        except BlockingIOError:
            continue
        if not block:
            selector.unregister(key.fileobj)
        elif len(block) > budget:
            raise CaptureError('Command output limit exceeded')
        else:
            output[key.data].extend(block)


def _capture(proc: subprocess.Popen, deadline: float, limit: int) -> dict:
    """Enforce a monotonic deadline even after both streams close."""
    output = {'stdout': bytearray(), 'stderr': bytearray()}
    with selectors.DefaultSelector() as selector:
        for name in output:
            stream = getattr(proc, name)
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, name)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CaptureError('Command deadline exceeded')
            if not selector.get_map() and _exited(proc):
                return output
            if selector.get_map():
                _drain(selector, output, remaining, limit)
            else:
                time.sleep(min(remaining, 0.1))


def run(command: list[str], *, timeout: float,
        limit: int = MAX_OUTPUT) -> subprocess.CompletedProcess[str]:
    """Run once, bound both streams and reap the original session leader."""
    if not 0 < timeout <= 60 or not 0 < limit <= MAX_OUTPUT:
        raise ValueError('Invalid command capture limits')
    deadline = time.monotonic() + timeout
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=True)
    try:
        try:
            output = _capture(proc, deadline, limit)
        finally:
            _cleanup(proc)
    finally:
        proc.stdout.close()
        proc.stderr.close()
    try:
        stdout = output['stdout'].decode('utf-8')
        stderr = output['stderr'].decode('utf-8')
    except UnicodeError as exc:
        raise CaptureError('Invalid command output encoding') from exc
    return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)
