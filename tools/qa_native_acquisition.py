"""Exercise bounded descriptor-relative reads of synthetic cgroup files."""
from __future__ import annotations

import os
import stat

from qa_disposable_contract import SHA, canonical, digest, pattern

MAX_BYTES = 4096
MAX_ENTRIES = 256
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
CONTROL_BYTES = {
    'cgroup.type': b'domain\n', 'cgroup.controllers': b'cpu memory pids\n',
    'cgroup.subtree_control': b'', 'cgroup.events': b'populated 0\nfrozen 0\n',
    'cgroup.procs': b'', 'cgroup.kill': None, 'pids.current': b'0\n',
    'pids.max': b'16\n', 'memory.max': b'134217728\n',
    'memory.swap.max': b'0\n', 'cpu.max': b'50000 100000\n',
}


def _identity(info: os.stat_result) -> tuple:
    """Retain exact local inode and metadata observation."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def scope_pin(info: os.stat_result) -> str:
    """Encode the local scope incarnation; not independent authentication."""
    return digest(canonical(_identity(info)))


def _named(directory: int, name: str) -> os.stat_result:
    """Observe a directory entry without following links."""
    return os.stat(name, dir_fd=directory, follow_symlinks=False)


def _inventory(directory: int) -> dict:
    """Reject descendants, aliases, unusual entries and large inventories."""
    entries = {}
    with os.scandir(directory) as scan:
        for entry in scan:
            if len(entries) >= MAX_ENTRIES:
                raise ValueError('inventory limit')
            info = entry.stat(follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('unexpected entry')
            entries[entry.name] = _identity(info)
    if not CONTROL_BYTES.keys() <= entries.keys():
        raise ValueError('missing controls')
    return entries


def _read(directory: int, name: str, expected: tuple) -> bytes:
    """Open without following links, bound bytes and recheck named inode."""
    if _identity(_named(directory, name)) != expected:
        raise ValueError('changed entry')
    fd = os.open(name, FILE_FLAGS, dir_fd=directory)
    try:
        before = os.fstat(fd)
        if (_identity(before) != expected or not stat.S_ISREG(before.st_mode)
                or before.st_nlink != 1 or before.st_size > MAX_BYTES):
            raise ValueError('invalid entry')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if (len(raw) > MAX_BYTES or len(raw) != before.st_size
                or _identity(os.fstat(fd)) != expected
                or _identity(_named(directory, name)) != expected):
            raise ValueError('changed or oversized entry')
        return raw
    finally:
        os.close(fd)


def _sample(directory: int) -> dict:
    """Capture one bounded synthetic leaf with a stable inventory."""
    before = _inventory(directory)
    for name, expected in CONTROL_BYTES.items():
        if (expected is not None
                and _read(directory, name, before[name]) != expected):
            raise ValueError('unexpected control bytes')
    if before != _inventory(directory):
        raise ValueError('changed inventory')
    return before


def _held(state: str) -> dict:
    """Return fixed diagnostics without raw names or execution authority."""
    return dict(schema='pve-toolkit/qa-native-acquisition-synthetic/1',
                state=state, native_verified=False, delegation_verified=False,
                containment_verified=False, freshness_verified=False,
                execution_allowed=False, cleanup_allowed=False,
                release_allowed=False)


def review(parent: int, scope: str, expected: str) -> dict:
    """Review an explicit caller-owned synthetic leaf without discovery."""
    try:
        if (not pattern(scope, r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}')
                or not pattern(expected, SHA)):
            raise ValueError('invalid scope pin')
        parent_before = _identity(os.fstat(parent))
        named = _named(parent, scope)
        if (not stat.S_ISDIR(named.st_mode) or scope_pin(named) != expected
                or named.st_uid != os.geteuid()):
            raise ValueError('invalid scope')
        fd = os.open(scope, DIR_FLAGS, dir_fd=parent)
        try:
            identity = _identity(os.fstat(fd))
            if identity != _identity(named):
                raise ValueError('changed scope')
            if _sample(fd) != _sample(fd):
                raise ValueError('changed samples')
            if (identity != _identity(os.fstat(fd))
                    or identity != _identity(_named(parent, scope))
                    or parent_before != _identity(os.fstat(parent))):
                raise ValueError('changed scope')
        finally:
            os.close(fd)
    except (OSError, ValueError, TypeError, OverflowError):
        return _held('invalid-or-changed-held')
    return _held('synthetic-observations-match-held')
