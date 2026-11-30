#!/usr/bin/python3
"""Small process-safe JSON cache for expensive read-only Suite inventories.

The PVE API invokes several helpers as short-lived processes, so an in-memory
cache cannot prevent duplicate lsblk/LVM/multipath scans across adjacent UI
requests.  This module keeps only short-lived read-only snapshots under /run.
Mutating operations explicitly invalidate their cache keys.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import time
import uuid

CACHE_ROOT = Path('/run/pve-toolkit/cache')


def _safe_key(key: str) -> str:
    if not key or any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._' for ch in key):
        raise ValueError('Invalid inventory cache key')
    return key


def _paths(key: str) -> tuple[Path, Path]:
    value = _safe_key(key)
    return CACHE_ROOT / f'{value}.json', CACHE_ROOT / f'{value}.lock'


def _prepare_root() -> None:
    CACHE_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if CACHE_ROOT.is_symlink():
        raise RuntimeError('Unsafe inventory cache directory')


@contextmanager
def _lock(path: Path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        with os.fdopen(fd, 'r+', encoding='utf-8') as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            yield
    finally:
        pass


def _read(path: Path, ttl: float):
    if ttl <= 0 or not path.is_file() or path.is_symlink():
        return None
    try:
        if time.time() - path.stat().st_mtime > ttl:
            return None
        payload = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(payload, dict) or 'data' not in payload:
            return None
        return payload['data']
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def _write(path: Path, data) -> None:
    temporary = path.parent / f'.{path.name}.{uuid.uuid4().hex}.tmp'
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump({'created_at': time.time(), 'data': data}, stream, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def get_or_build(key: str, ttl: float, builder):
    """Return a recent cached value without hiding builder failures.

    Cache setup/read/write failures are non-fatal, but the inventory builder is
    executed at most once per call.  In particular, a RuntimeError/OSError from
    the hardware inventory must propagate to the API instead of triggering a
    second scan that can hide the original failure or double the work.
    """
    try:
        _prepare_root()
        path, lock_path = _paths(key)
    except (OSError, RuntimeError, ValueError):
        return builder()

    cached = _read(path, ttl)
    if cached is not None:
        return cached

    try:
        lock = _lock(lock_path)
        lock.__enter__()
    except (OSError, RuntimeError):
        return builder()

    try:
        cached = _read(path, ttl)
        if cached is not None:
            return cached
        value = builder()
        try:
            _write(path, value)
        except (OSError, RuntimeError, ValueError):
            # A successful inventory remains useful even if cache persistence
            # failed.  Do not rerun the builder.
            pass
        return value
    finally:
        lock.__exit__(None, None, None)


def invalidate(key: str) -> None:
    """Best-effort invalidation used after connect/LVM/wipe mutations."""
    try:
        _prepare_root()
        path, _ = _paths(key)
        path.unlink(missing_ok=True)
    except (OSError, RuntimeError, ValueError):
        pass
