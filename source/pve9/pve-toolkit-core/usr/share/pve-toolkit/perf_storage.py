"""Measure a storage path with pveperf and find what uses its space."""
from __future__ import annotations

import heapq
import os
from pathlib import Path
import socket
import time
from typing import Any

import perf_process
import perf_state

PVEPERF = '/usr/bin/pveperf'
DISK_SCAN_ENTRY_LIMIT = 2_000_000


def parse_pveperf(text: str) -> list[dict[str, str]]:
    """Parse and return pveperf."""
    rows = []
    for line in text.splitlines():
        key, sep, value = line.partition(':')
        if sep:
            rows.append({'metric': key.strip(), 'value': value.strip()})
    return rows


def validate_pveperf_path(path: str) -> Path:
    """Validate pveperf path."""
    target = Path(path)
    if not target.is_absolute() or not target.exists() or not target.is_dir():
        raise ValueError('pveperf path must be an existing absolute directory')
    return target


def do_pveperf(path: str, job: str | None = None) -> dict[str, Any]:
    """Implement the do pveperf operation used by this module."""
    target = validate_pveperf_path(path)
    perf_state._raise_if_cancelled(job)
    proc = perf_process.run([PVEPERF, str(target)], 180, perf_state.cancel_file(job) if job else None)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or 'pveperf failed')
    return {
        'ok': True, 'path': str(target),
        'metrics': parse_pveperf(proc.stdout), 'raw': proc.stdout,
    }


def validate_disk_scan(path: str, depth: int, top: int) -> Path:
    """Validate one bounded read-only disk-usage request."""
    target = Path(path)
    if not target.is_absolute() or not target.exists() or not target.is_dir():
        raise ValueError('Disk usage path must be an existing absolute directory')
    if not 1 <= depth <= 5:
        raise ValueError('Disk usage depth must be between 1 and 5')
    if not 5 <= top <= 100:
        raise ValueError('Disk usage Top-N must be between 5 and 100')
    return target


def _push_top(heap: list[tuple[int, str]], size: int, path: str, limit: int) -> None:
    """Keep only the largest ``limit`` entries without retaining the full file list."""
    row = (size, path)
    if len(heap) < limit:
        heapq.heappush(heap, row)
    elif row > heap[0]:
        heapq.heapreplace(heap, row)


def _add_directory_bytes(root: Path, path: Path, size: int, depth: int, totals: dict[str, int]) -> None:
    """Accumulate one file into reportable ancestors up to the selected depth."""
    parent = path.parent
    while True:
        try:
            relative_depth = len(parent.relative_to(root).parts)
        except ValueError:
            return
        if relative_depth <= depth:
            totals[str(parent)] = totals.get(str(parent), 0) + size
        if parent == root:
            return
        parent = parent.parent


def _filesystem_capacity(path: Path) -> dict[str, Any]:
    """Return byte and percentage capacity for the filesystem containing ``path``."""
    data = os.statvfs(path)
    total = data.f_blocks * data.f_frsize
    free = data.f_bavail * data.f_frsize
    used = max(0, total - free)
    return {'total': total, 'used': used, 'free': free,
            'percent': round((used * 100 / total) if total else 0, 2)}


def _scan_tree(root: Path, depth: int, top: int, job: str | None) -> tuple[dict[str, int], list[tuple[int, str]], int, bool]:
    """Scan one filesystem without following symlinks or crossing mount devices."""
    device = root.stat().st_dev
    totals: dict[str, int] = {str(root): 0}
    largest: list[tuple[int, str]] = []
    stack = [root]
    entries = 0
    truncated = False
    while stack:
        perf_state._raise_if_cancelled(job)
        directory = stack.pop()
        try:
            children = os.scandir(directory)
        except OSError:
            continue
        with children:
            for entry in children:
                entries += 1
                if entries > DISK_SCAN_ENTRY_LIMIT:
                    truncated = True
                    stack.clear()
                    break
                if entries % 256 == 0:
                    perf_state._raise_if_cancelled(job)
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if info.st_dev != device or entry.is_symlink():
                    continue
                item = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    stack.append(item)
                elif entry.is_file(follow_symlinks=False):
                    _push_top(largest, info.st_size, str(item), top)
                    _add_directory_bytes(root, item, info.st_size, depth, totals)
    return totals, largest, entries, truncated


def _disk_findings(capacity: dict[str, Any]) -> list[dict[str, Any]]:
    """Report filesystem pressure without inspecting retained product state."""
    percent = float(capacity.get('percent') or 0)
    if percent < 85:
        return []
    return [{'severity': 'critical' if percent >= 95 else 'warning',
             'message': f'Filesystem is {percent:.1f}% full'}]


def do_disk_usage(path: str, depth: int, top: int, job: str | None = None) -> dict[str, Any]:
    """Analyze capacity and largest files/directories on one filesystem."""
    root = validate_disk_scan(path, depth, top)
    started = time.monotonic()
    capacity = _filesystem_capacity(root)
    totals, files, entries, truncated = _scan_tree(root, depth, top, job)
    directories = [
        {'path': name, 'bytes': size}
        for name, size in sorted(totals.items(), key=lambda row: row[1], reverse=True)
        if name != str(root)
    ][:top]
    largest = [{'path': name, 'bytes': size} for size, name in sorted(files, reverse=True)]
    return {
        'ok': True, 'node': socket.gethostname().split('.')[0], 'path': str(root),
        'depth': depth, 'top': top, 'filesystem': capacity, 'directories': directories,
        'files': largest, 'findings': _disk_findings(capacity), 'entries': entries,
        'truncated': truncated, 'elapsed': round(time.monotonic() - started, 3),
    }
