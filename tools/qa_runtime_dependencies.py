"""Bound local self dependency observations; never assert native closure."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
import time
from pathlib import Path

from qa_disposable_contract import SHA, canonical, digest, pattern
from qa_native_identity import _file_identity, _read

MAX_MAPS = 1024 * 1024
MAX_ROWS = 4096
MAX_FILES = 128
MAX_BYTES = 128 * 1024 * 1024
MAX_SPAN = 5_000_000_000
MAP = re.compile(rb'([0-9a-f]+)-([0-9a-f]+) ([r-][w-][x-][ps]) '
                 rb'[0-9a-f]+ ([0-9a-f]+):([0-9a-f]+) ([0-9]+)(?: +([^ ].*))? *')
KERNEL = {b'[heap]', b'[stack]', b'[vvar]', b'[vvar_vclock]',
          b'[vdso]', b'[vsyscall]'}


def _path(value: str) -> str:
    """Reject ambiguous or noncanonical locators, including deleted maps."""
    if (type(value) is not str or not value.startswith('/')
            or len(value) > 4096 or '\\' in value or value.endswith(' (deleted)')
            or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or os.path.normpath(value) != value or value.startswith('//')):
        raise ValueError('invalid path')
    return value


def mapped_files(raw: bytes) -> dict[str, tuple[int, int]]:
    """Extract file-backed map claims and refuse unknown executable maps."""
    if not raw or len(raw) > MAX_MAPS or not raw.endswith(b'\n'):
        raise ValueError('map bound')
    lines = raw.splitlines()
    if len(lines) > MAX_ROWS:
        raise ValueError('map rows')
    result = {}
    end = 0
    for line in lines:
        match = MAP.fullmatch(line)
        if not match:
            raise ValueError('invalid map')
        low, high, mode, major, minor, inode, path = match.groups()
        start, stop = int(low, 16), int(high, 16)
        if not end <= start < stop:
            raise ValueError('overlapping maps')
        end = stop
        dev = os.makedev(int(major, 16), int(minor, 16))
        ino = int(inode)
        if not ino:
            if dev or (path is not None and path not in KERNEL) or (
                    b'x' in mode and path not in {b'[vdso]', b'[vsyscall]'}):
                raise ValueError('unknown anonymous map')
            continue
        name = _path(os.fsdecode(path or b''))
        if result.setdefault(name, (dev, ino)) != (dev, ino):
            raise ValueError('map identity conflict')
        if len(result) > MAX_FILES:
            raise ValueError('file count')
    return result


def module_files() -> dict[str, str]:
    """Collect current file-origin claims, not proof of executed bytecode."""
    entries = tuple(sys.modules.items())
    if len(entries) > MAX_ROWS:
        raise ValueError('module count')
    result = {}
    for name, mod in entries:
        if mod is None:
            raise ValueError('unavailable module')
        spec = getattr(mod, '__spec__', None)
        origin = getattr(spec, 'origin', None)
        path = getattr(mod, '__file__', None)
        if origin in ('built-in', 'frozen') and path is None:
            continue
        if name == '__main__' and spec is None and path:
            origin = path
        if not path or (origin != path and origin != 'frozen'):
            raise ValueError('unknown module origin')
        if type(name) is not str or not 0 < len(name) <= 256:
            raise ValueError('module name')
        result[name] = _path(path)
    return result


def _hash_file(path: str, mapped: tuple[int, int] | None, cap: int) -> tuple:
    """Hash opened regular bytes and corroborate mapped device/inode."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        ident = _file_identity(info)
        if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= cap
                or (mapped is not None and mapped != (info.st_dev, info.st_ino))):
            raise ValueError('file identity or size')
        total, hasher = 0, hashlib.sha256()
        while True:
            block = os.read(fd, min(65536, cap + 1 - total))
            if not block:
                break
            total += len(block)
            if total > cap:
                raise ValueError('file budget')
            hasher.update(block)
        if (total != info.st_size or _file_identity(os.fstat(fd)) != ident
                or _file_identity(os.stat(path, follow_symlinks=False)) != ident):
            raise ValueError('file drift')
        return ident, total, hasher.hexdigest()
    finally:
        os.close(fd)


def _sample() -> tuple[str, int]:
    """Hash a bounded union of current file-origin and map observations."""
    modules = module_files()
    maps = mapped_files(_read(Path('/proc/self/maps'), MAX_MAPS))
    paths = sorted(set(modules.values()) | set(maps))
    if not paths or len(paths) > MAX_FILES:
        raise ValueError('file count')
    remaining, rows = MAX_BYTES, []
    for path in paths:
        identity, size, pin = _hash_file(path, maps.get(path), remaining)
        remaining -= size
        rows.append((path, identity, size, pin))
    if (modules != module_files()
            or maps != mapped_files(_read(Path('/proc/self/maps'), MAX_MAPS))):
        raise ValueError('dependency drift')
    return digest(canonical([modules, rows])), len(paths)


def _held(state: str, count: int = 0) -> dict:
    """Report fixed diagnostics; matching observations grant no authority."""
    return dict(schema='pve-toolkit/qa-runtime-dependencies-local/1',
                state=state, observed_files=count, dependency_closure_verified=False,
                loaded_bytes_verified=False, child_identity_verified=False,
                provenance_verified=False, execution_allowed=False,
                cleanup_allowed=False, release_allowed=False)


def review(expected: str) -> dict:
    """Compare two local self observations against a supplied digest pin."""
    if not pattern(expected, SHA):
        return _held('invalid-pin-held')
    try:
        start = time.monotonic_ns()
        first, second = _sample(), _sample()
        elapsed = time.monotonic_ns() - start
        if not 0 <= elapsed <= MAX_SPAN or first != second or first[0] != expected:
            return _held('mismatch-or-late-held')
    except (OSError, ValueError, TypeError, OverflowError):
        return _held('unavailable-held')
    return _held('local-observations-match-held', first[1])
