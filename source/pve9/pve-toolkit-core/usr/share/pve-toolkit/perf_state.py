"""Files of the performance jobs: folder, lock, records and cancellation."""
from __future__ import annotations

import fcntl
from contextlib import contextmanager
from contextvars import ContextVar
import json
import math
import os
from pathlib import Path
import re
import socket
import stat
import time
import uuid
from typing import Any, Iterator

LEGACY_STATE_DIR = Path('/var/tmp/pve-toolkit-performance')
STATE_DIR = Path('/var/tmp/pve-toolkit-performance-v1')
JOB_SCHEMA = 'pve-toolkit/performance-job/1'
BACKGROUND_KINDS = {'pveperf', 'disk-usage', 'iperf3-client', 'rdma-client'}
MAX_STATE_ENTRIES = 180
MAX_STATE_BYTES = 8 * 1024 * 1024


class BenchmarkCancelled(RuntimeError):
    """Raised after a benchmark process group is cancelled by the user."""


class ExecutionStateUncertain(RuntimeError):
    """Execution could not be reconciled with its retained claim."""


# Only set by the local claimed worker; direct diagnostics have no claim.
_EXECUTION_CLAIM: ContextVar[tuple[str, int, tuple[bytes, tuple[int, ...]]] | None] = (
    ContextVar('performance_execution_claim', default=None)
)
_OBSERVED_CANCEL: ContextVar[tuple[int, ...] | None] = (
    ContextVar('performance_observed_cancel', default=None)
)


class StateDurabilityUncertain(OSError):
    """A published state transition has an unconfirmed durable outcome."""


def open_state_directory(create: bool = False) -> int:
    """Open private state and durably establish its name before new work."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(STATE_DIR.parent, flags)
    try:
        if create:
            try:
                os.mkdir(STATE_DIR.name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
        fd = os.open(STATE_DIR.name, flags, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError('Unsafe performance state directory')
            if create:
                # Also retry a previous uncertain directory creation.
                os.fsync(parent)
        except BaseException:
            os.close(fd)
            raise
        return fd
    finally:
        os.close(parent)


def require_state_capacity() -> None:
    """Refuse new work near capacity without removing any existing entries."""
    fd = open_state_directory(create=True)
    try:
        with os.scandir(fd) as entries:
            for count, _ in enumerate(entries, start=1):
                if count >= MAX_STATE_ENTRIES - 4:
                    raise ValueError('Performance state capacity requires review')
    finally:
        os.close(fd)


def cancel_file(job: str) -> Path:
    """Return the validated cancellation marker for a client benchmark job."""
    if not re.fullmatch(r'[a-f0-9]{32}', job):
        raise ValueError('Invalid job id')
    return STATE_DIR / f'{job}.cancel'


def _marker_present(path: Path) -> bool:
    """Treat even a malformed marker as a stop request; propagate IO errors."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _cancel_identity(directory: int, job: str) -> tuple[int, ...] | None:
    """Observe marker identity without following links or opening special files."""
    try:
        info = os.stat(cancel_file(job).name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    return _file_identity(info)


def _execution_cancel_requested(path: Path | None) -> bool:
    """Corroborate the executing worker's claim before observing cancellation."""
    claim = _EXECUTION_CLAIM.get()
    if claim is None:
        return path is not None and _marker_present(path)
    job, directory, expected = claim
    try:
        if path is not None and path != cancel_file(job):
            raise ValueError('Execution cancellation scope changed')
        if _state_snapshot(directory, job) != expected:
            raise ValueError('Execution claim changed')
        marker = _cancel_identity(directory, job)
        previous = _OBSERVED_CANCEL.get()
        if previous is not None and marker != previous:
            raise ValueError('Previously observed cancellation intent changed')
        if marker is not None:
            _OBSERVED_CANCEL.set(marker)
        if _state_snapshot(directory, job) != expected:
            raise ValueError('Execution claim changed')
        return marker is not None
    except (OSError, ValueError) as exc:
        raise ExecutionStateUncertain('Execution claim unavailable; do not replay') from exc


def _cancel_requested(job: str | None) -> bool:
    return _execution_cancel_requested(cancel_file(job) if job else None)


def _raise_if_cancelled(job: str | None) -> None:
    if _cancel_requested(job):
        raise BenchmarkCancelled('Benchmark cancelled by user')


def state_file(job: str) -> Path:
    """Implement the state file operation used by this module."""
    if not re.fullmatch(r'[a-f0-9]{32}', job):
        raise ValueError('Invalid job id')
    return STATE_DIR / f'{job}.json'


def validate_owner(owner: str) -> str:
    """Accept the full trusted PVE principal, including a token suffix."""
    if (not isinstance(owner, str) or len(owner) > 256
            or not re.fullmatch(r'[^\s@!]+@[^\s@!]+(?:![^\s@!]+)?', owner)
            or any(ord(char) < 33 or ord(char) == 127 for char in owner)):
        raise ValueError('Invalid performance job principal')
    return owner


@contextmanager
def state_lock(create: bool = False) -> Iterator[int]:
    """Serialize cooperative reservation and claim without blocking forever."""
    fd = open_state_directory(create)
    try:
        deadline = time.monotonic() + 2
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise ValueError('Performance state lock unavailable')
                time.sleep(0.05)
        yield fd
    finally:
        os.close(fd)


def require_fresh_namespace() -> None:
    """Never infer old processes have exited from a new empty directory."""
    try:
        LEGACY_STATE_DIR.lstat()
    except FileNotFoundError:
        return
    raise ValueError(f'Old performance job records: {LEGACY_STATE_DIR}'
                     '. Check that no old job runs, then move this folder away.')


def encode_state(data: dict[str, Any]) -> bytes:
    """Reject unserializable or oversized state before filesystem access."""
    raw = (json.dumps(data, sort_keys=True, allow_nan=False) + '\n').encode()
    if len(raw) > MAX_STATE_BYTES:
        raise ValueError('Performance job state exceeds limit')
    return raw


def _directory_identity(fd: int) -> tuple[int, int]:
    """Require the locked directory to remain the configured namespace."""
    info = os.fstat(fd)
    named = STATE_DIR.lstat()
    if (not stat.S_ISDIR(named.st_mode) or named.st_uid != os.geteuid()
            or stat.S_IMODE(named.st_mode) != 0o700
            or (info.st_dev, info.st_ino) != (named.st_dev, named.st_ino)):
        raise ValueError('Performance state directory changed')
    return info.st_dev, info.st_ino


def _file_identity(info: os.stat_result) -> tuple[int, ...]:
    """Compare metadata without the access time modified by reads."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
            info.st_gid, info.st_nlink, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns)


def _publish_state(fd: int, job: str, raw: bytes, *,
                   expected: tuple[bytes, tuple[int, ...]] | None = None,
                   create_only: bool = False) -> tuple[bytes, tuple[int, ...]]:
    """Publish within the pinned directory; never replace a stale claim."""
    name = state_file(job).name
    tmp = f'.{job}.{uuid.uuid4().hex}.tmp'
    _directory_identity(fd)
    raw_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=fd)
    try:
        with os.fdopen(raw_fd, 'wb') as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
            written = os.fstat(handle.fileno())
        _directory_identity(fd)
        if expected is not None and _state_snapshot(fd, job) != expected:
            raise ValueError('Performance reservation changed; do not replay')
        if create_only:
            os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            os.unlink(tmp, dir_fd=fd)
        else:
            os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        try:
            os.fsync(fd)
            snapshot = _state_snapshot(fd, job)
            if (snapshot[0] != raw
                    or snapshot[1][2:4] != (written.st_dev, written.st_ino)):
                raise ValueError('Performance publication readback differs')
            return snapshot
        except (OSError, ValueError) as exc:
            raise StateDurabilityUncertain(
                'Performance state published; durability unknown; do not replay') from exc
    finally:
        try:
            os.unlink(tmp, dir_fd=fd)
        except FileNotFoundError:
            pass


def write_state(job: str, data: dict[str, Any], *, directory: int | None = None,
                expected: tuple[bytes, tuple[int, ...]] | None = None,
                create_only: bool = False) -> tuple[bytes, tuple[int, ...]]:
    """Publish bounded state, optionally against a locked record snapshot."""
    raw = encode_state(data)
    if directory is not None:
        return _publish_state(directory, job, raw, expected=expected,
                              create_only=create_only)
    fd = open_state_directory()
    try:
        return _publish_state(fd, job, raw, expected=expected, create_only=create_only)
    finally:
        os.close(fd)


def _state_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON fields in a retained job record."""
    payload: dict[str, Any] = {}
    for key, value in pairs:
        if key in payload:
            raise ValueError('Duplicate performance job field')
        payload[key] = value
    return payload


def _finite_state_number(value: str) -> float:
    """Reject nonfinite JSON numbers, including exponent overflow."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('Invalid performance job number')
    return number


def _state_snapshot(fd: int, job: str, limit: int = MAX_STATE_BYTES
                    ) -> tuple[bytes, tuple[int, ...]]:
    """Read bounded state with descriptor, name and namespace corroboration."""
    limit = min(limit, MAX_STATE_BYTES)
    if limit <= 0:
        raise ValueError('Performance state scan budget exhausted')
    directory = _directory_identity(fd)
    name = state_file(job).name
    raw_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(raw_fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError('Unsafe performance job file')
        if info.st_size > limit:
            raise ValueError('Performance job state exceeds limit')
        raw = handle.read(limit + 1)
        identity = _file_identity(info)
        named = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (len(raw) != info.st_size or identity != _file_identity(named)
                or identity != _file_identity(os.fstat(handle.fileno()))
                or directory != _directory_identity(fd)):
            raise ValueError('Performance state changed during read')
    return raw, directory + identity


def _read_state_bytes(job: str, limit: int = MAX_STATE_BYTES) -> bytes:
    """Read private state within both the record and caller byte budgets."""
    fd = open_state_directory()
    try:
        return _state_snapshot(fd, job, limit)[0]
    finally:
        os.close(fd)


def _decode_state_record(raw: bytes) -> Any:
    """Decode bounded state and reject ambiguous or nonfinite JSON."""
    try:
        payload = json.loads(raw.decode('utf-8'), object_pairs_hook=_state_pairs,
                             parse_constant=_finite_state_number,
                             parse_float=_finite_state_number)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid performance job encoding') from exc
    return payload


def _read_state_record(job: str) -> Any:
    """Read bounded private state without interpreting its schema."""
    return _decode_state_record(_read_state_bytes(job, MAX_STATE_BYTES))


def load_state(job: str, owner: str) -> dict[str, Any]:
    """Read background state and require exact owner, node and schema."""
    return _validate_job_state(_read_state_record(job), job, owner)


def _validate_job_state(payload: Any, job: str, owner: str) -> dict[str, Any]:
    """Validate the record obtained from a single pinned observation."""
    validate_owner(owner)
    if (not isinstance(payload, dict) or payload.get('job') != job
            or payload.get('node') != socket.gethostname().split('.')[0]
            or payload.get('schema') != JOB_SCHEMA or payload.get('owner') != owner
            or payload.get('kind') not in BACKGROUND_KINDS
            or payload.get('status') not in ('queued', 'running', 'complete', 'error',
                                             'cancelled')):
        raise ValueError('Invalid performance job identity or state')
    return payload
