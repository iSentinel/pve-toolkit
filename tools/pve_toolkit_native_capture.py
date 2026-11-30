"""Bounded JSON capture for fixed, read-only native PVE commands."""
import json
import math
import os
import selectors
import signal
import subprocess
import time
from typing import Any

MAX_RESPONSE = 8 * 1024 * 1024
MAX_ROWS = 4096


def unique_object(pairs: list[tuple[str, Any]]) -> dict:
    """Reject duplicate object keys, including nested objects."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def finite_number(value: str) -> float:
    """Reject NaN, infinity and overflowing JSON exponent values."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('non-finite JSON number')
    return number


def decode_json(raw: bytes) -> Any:
    """Decode strict UTF-8 JSON within the fixed response budget."""
    if len(raw) > MAX_RESPONSE:
        raise ValueError('response limit exceeded')
    return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object,
                      parse_constant=finite_number, parse_float=finite_number)


def remaining(deadline: float) -> float:
    """Return the remaining monotonic time or refuse a late response."""
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError('native API deadline exceeded')
    return seconds


def read_stdout(stream: Any, deadline: float, limit: int) -> bytes:
    """Read at most limit + 1 bytes, without unbounded buffering."""
    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(stream, selectors.EVENT_READ)
        while True:
            if not selector.select(remaining(deadline)):
                raise TimeoutError('native API deadline exceeded')
            chunk = os.read(stream.fileno(), min(65536, limit - len(data) + 1))
            if not chunk:
                return bytes(data)
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError('response limit exceeded')


def stop_process(proc: subprocess.Popen) -> None:
    """Terminate the isolated command group and reap its direct child."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=2)


def capture_json(command: list[str], *, timeout: float = 15,
                 limit: int = MAX_RESPONSE) -> Any:
    """Capture a fixed caller-generated command with bounded stdout and time."""
    if not 0 < limit <= MAX_RESPONSE or not 0 < timeout <= 15:
        raise ValueError('invalid capture limits')
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          start_new_session=True) as proc:
        try:
            raw = read_stdout(proc.stdout, deadline, limit)
            if proc.wait(timeout=remaining(deadline)):
                raise ValueError('native API command failed')
            result = decode_json(raw)
            remaining(deadline)
            return result
        except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
            stop_process(proc)
            raise
