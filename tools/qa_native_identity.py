"""Observe only the local interpreter and visible cgroup mount; never admit QA."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import time
from pathlib import Path

from qa_disposable_contract import SHA, canonical, digest, pattern
from qa_synthetic_runner import _stat_identity

ROOT = '/sys/fs/cgroup'
PROC = Path('/proc/self')
MAX_EXE = 64 * 1024 * 1024
MAX_PROC = 1024 * 1024
MAX_SPAN = 5_000_000_000
PINS = {'boot_sha256', 'namespace_sha256', 'process_sha256',
        'executable_sha256', 'mount_sha256'}


def _read(path: Path, limit: int = 4096) -> bytes:
    """Bound kernel text even when its reported stat size is zero."""
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError('invalid kernel record')
    return raw


def _inode(info: os.stat_result) -> tuple:
    """Return the device and inode of an opened object."""
    return info.st_dev, info.st_ino


def _file_identity(info: os.stat_result) -> tuple:
    """Retain executable metadata for a bounded read."""
    return (*_inode(info), info.st_mode, info.st_uid, info.st_gid,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _executable() -> str:
    """Hash the opened proc self executable, checking metadata before/after."""
    fd = os.open(PROC / 'exe', os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        identity = _file_identity(info)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_EXE:
            raise ValueError('invalid executable')
        total = 0
        hasher = hashlib.sha256()
        while True:
            chunk = os.read(fd, min(65536, MAX_EXE + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_EXE:
                raise ValueError('executable cap')
            hasher.update(chunk)
        if (total != info.st_size or _file_identity(os.fstat(fd)) != identity
                or _file_identity(os.stat(PROC / 'exe')) != identity):
            raise ValueError('executable drift')
        return hasher.hexdigest()
    finally:
        os.close(fd)


def _mount_id(raw: bytes) -> int:
    """Parse exactly one positive mount ID from bounded fdinfo."""
    rows = re.findall(rb'^mnt_id:[ \t]*([1-9][0-9]{0,18})$', raw, re.M)
    if len(rows) != 1 or len(re.findall(rb'^mnt_id:', raw, re.M)) != 1:
        raise ValueError('ambiguous mount id')
    return int(rows[0])


def _mount_claim(raw: bytes, mount_id: int) -> tuple[str, str]:
    """Bind the visible root to its opened descriptor mount ID."""
    matches = []
    for line in raw.decode('ascii').splitlines():
        left, sep, right = line.partition(' - ')
        fields, fs = left.split(), right.split()
        if not sep or len(fields) < 6 or len(fs) != 3:
            raise ValueError('malformed mount record')
        if fields[4] == ROOT or fields[0] == str(mount_id):
            matches.append((fields, fs, line))
    if len(matches) != 1:
        raise ValueError('ambiguous mount')
    fields, fs, line = matches[0]
    if fields[0] != str(mount_id) or fields[4] != ROOT or fs[0] != 'cgroup2':
        raise ValueError('mount mismatch')
    options = [set(value.split(',')) for value in (fields[5], fs[2])]
    if any(len({'ro', 'rw'} & value) != 1 for value in options):
        raise ValueError('invalid mount options')
    mode = 'read-only' if any('ro' in value for value in options) else 'rw-reported'
    return digest(line.encode('ascii')), mode


def _mount() -> tuple[str, str]:
    """Compare named and opened root identity, mount ID and read-only flag."""
    fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                 | os.O_CLOEXEC)
    try:
        before = _inode(os.fstat(fd))
        mid = _mount_id(_read(PROC / 'fdinfo' / str(fd)))
        pin, mode = _mount_claim(_read(PROC / 'mountinfo', MAX_PROC), mid)
        if (_inode(os.stat(ROOT, follow_symlinks=False)) != before
                or _mount_id(_read(PROC / 'fdinfo' / str(fd))) != mid
                or bool(os.fstatvfs(fd).f_flag & os.ST_RDONLY) !=
                (mode == 'read-only')):
            raise ValueError('mount drift')
        return digest(canonical([before, pin])), mode
    finally:
        os.close(fd)


def _sample() -> tuple[dict, str]:
    """Collect self-only claims without paths or process IDs in the output."""
    boot = _read(Path('/proc/sys/kernel/random/boot_id')).strip()
    if not re.fullmatch(rb'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}', boot):
        raise ValueError('invalid boot id')
    namespaces = [_inode(os.stat(PROC / 'ns' / name))
                  for name in ('mnt', 'cgroup')]
    pid = os.getpid()
    parent, ticks = _stat_identity(_read(PROC / 'stat'), pid)
    mount, mode = _mount()
    return dict(boot_sha256=digest(boot),
                namespace_sha256=digest(canonical(namespaces)),
                process_sha256=digest(canonical([pid, parent, ticks])),
                executable_sha256=_executable(), mount_sha256=mount), mode


def _held(state: str, mode: str = 'unavailable') -> dict:
    """Return fixed diagnostics; equality is not authenticated provenance."""
    return dict(schema='pve-toolkit/qa-native-identity-local/1',
                state=state, mount=mode, provenance_verified=False,
                identity_verified=False, delegation_verified=False,
                containment_verified=False, execution_allowed=False,
                cleanup_allowed=False, release_allowed=False)


def review(expected: dict) -> dict:
    """Compare two self observations to explicit caller pins; remain held."""
    if (type(expected) is not dict or set(expected) != PINS
            or not all(pattern(value, SHA) for value in expected.values())):
        return _held('invalid-pins-held')
    try:
        start = time.monotonic_ns()
        first, mode = _sample()
        second, second_mode = _sample()
        elapsed = time.monotonic_ns() - start
        if (not 0 <= elapsed <= MAX_SPAN or first != second
                or mode != second_mode or first != expected):
            return _held('mismatch-or-late-held')
    except (OSError, ValueError, OverflowError):
        return _held('unavailable-held')
    return _held('local-claims-match-held', mode)
