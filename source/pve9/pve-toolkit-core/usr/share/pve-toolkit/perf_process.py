"""Run a command with limits for time and output, and stop its processes."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import selectors
import subprocess
import time

import perf_state

TIMEOUT = '/usr/bin/timeout'
MAX_COMMAND_OUTPUT = 2 * 1024 * 1024


class ProcessCleanupUncertain(RuntimeError):
    """The owned process group's termination could not be reconciled."""


def _leader_exited(proc: subprocess.Popen[bytes]) -> bool:
    """Observe without reaping, so the session leader PID cannot be reused."""
    if proc.returncode is not None:
        raise ProcessCleanupUncertain('Process group leader was already reaped')
    try:
        return os.waitid(os.P_PID, proc.pid,
                         os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except OSError as exc:
        raise ProcessCleanupUncertain('Unable to verify owned process leader') from exc


def _signal_owned_group(proc: subprocess.Popen[bytes], sig: int) -> None:
    """Signal only the unreaped leader's newly created process group."""
    _leader_exited(proc)
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass
    except OSError as exc:
        raise ProcessCleanupUncertain('Unable to signal owned process group') from exc


def _reap_leader(proc: subprocess.Popen[bytes]) -> None:
    """Reap within a bounded interval; never block indefinitely on cleanup."""
    try:
        proc.wait(timeout=1.0)
    except subprocess.TimeoutExpired as exc:
        raise ProcessCleanupUncertain('Process leader did not exit after cleanup') from exc


def _terminate_process_group(proc: subprocess.Popen[bytes], grace: float = 0.5) -> None:
    """Signal residual group members even if the original leader has exited."""
    _signal_owned_group(proc, signal.SIGTERM)
    # Do not reap or return early: descendants can ignore TERM after leader exit.
    time.sleep(grace)
    _signal_owned_group(proc, signal.SIGKILL)
    _reap_leader(proc)


def _read_command_output(selector: selectors.BaseSelector,
                         output: dict[str, bytearray], remaining: float) -> None:
    """Drain bounded chunks without ever retaining more than the output cap."""
    for key, _ in selector.select(min(remaining, 0.2)):
        try:
            block = os.read(key.fileobj.fileno(), 65536)
        except BlockingIOError:
            continue
        if not block:
            selector.unregister(key.fileobj)
            continue
        if sum(map(len, output.values())) + len(block) > MAX_COMMAND_OUTPUT:
            raise RuntimeError('Command output exceeded the 2 MiB limit')
        output[key.data].extend(block)


def _capture_command(proc: subprocess.Popen[bytes], command: list[str],
                     timeout: float, deadline: float,
                     cancel_path: Path | None) -> dict[str, bytearray]:
    """Poll cancellation and deadline even after both output streams close."""
    output = {"stdout": bytearray(), "stderr": bytearray()}
    with selectors.DefaultSelector() as selector:
        for name in output:
            stream = getattr(proc, name)
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, name)
        while True:
            cancelled = perf_state._execution_cancel_requested(cancel_path)
            exited = _leader_exited(proc)
            if cancelled:
                if exited:
                    raise perf_state.ExecutionStateUncertain('Cancellation observed after leader exit')
                raise perf_state.BenchmarkCancelled('Benchmark cancelled by user')
            if not selector.get_map() and exited:
                return output
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout)
            if selector.get_map():
                _read_command_output(selector, output, remaining)
            else:
                time.sleep(min(remaining, 0.2))


def run(command: list[str], timeout: float,
        cancel_path: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Bound output, execution and leader reaping for an owned process group."""
    deadline = time.monotonic() + timeout
    if perf_state._execution_cancel_requested(cancel_path):
        raise perf_state.BenchmarkCancelled('Benchmark cancelled before command start')
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=True)
    try:
        try:
            output = _capture_command(proc, command, timeout, deadline, cancel_path)
        except BaseException:
            _terminate_process_group(proc)
            raise
        # The leader has exited without being reaped. Signal any residual
        # group members before reaping; this is not proof of a group-empty state.
        _signal_owned_group(proc, signal.SIGKILL)
        _reap_leader(proc)
    finally:
        proc.stdout.close()
        proc.stderr.close()
    return subprocess.CompletedProcess(command, proc.returncode,
                                       output['stdout'].decode('utf-8', errors='replace'),
        output['stderr'].decode('utf-8', errors='replace'))


def process_identity(pid: int) -> dict[str, str]:
    """Identify the process incarnation, including across host reboots."""
    stat = Path(f'/proc/{pid}/stat').read_text()
    fields = stat.rsplit(')', 1)[1].split()
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    return {'start_ticks': fields[19], 'boot_id': boot}
