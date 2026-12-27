"""Measure a storage path with pveperf and find what uses its space."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
import heapq
import os
from pathlib import Path
import socket
import stat
import time
from typing import Any

import perf_process
import perf_state

PVEPERF = '/usr/bin/pveperf'
DISK_SCAN_ENTRY_LIMIT = 2_000_000
# Files with several names that the scan remembers, to count each file once.
DISK_SCAN_LINK_LIMIT = 200_000
# Paths without access that the report names. The rest is only counted.
DISK_SCAN_SKIPPED_NAMES = 10
# POSIX counts the space of a file in blocks of this size on every filesystem.
BLOCK_BYTES = 512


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


@dataclass
class DiskScan:
    """What one scan has found so far.

    Two sizes are kept for each file: the space it takes on the disk and its
    length. A sparse file is long but takes little space.
    """

    root: Path
    depth: int
    top: int
    # Path of a directory: [space on disk, length] of the files below it.
    totals: dict[str, list[int]] = field(default_factory=dict)
    # The files that take most space: (space on disk, length, path).
    largest: list[tuple[int, int, str]] = field(default_factory=list)
    links: set[int] = field(default_factory=set)
    links_truncated: bool = False
    entries: int = 0
    truncated: bool = False
    skipped: int = 0
    skipped_paths: list[str] = field(default_factory=list)

    def skip(self, path: str, error: OSError) -> None:
        """Remember an entry that could not be read.

        A file that was deleted during the scan is not missing in the result.
        """
        if isinstance(error, FileNotFoundError):
            return
        self.skipped += 1
        if len(self.skipped_paths) < DISK_SCAN_SKIPPED_NAMES:
            self.skipped_paths.append(path)

    def seen(self, info: os.stat_result) -> bool:
        """Tell whether this file was counted before under another name.

        The scan stays on one filesystem, so the inode number is enough.
        """
        if info.st_nlink < 2:
            return False
        if info.st_ino in self.links:
            return True
        if len(self.links) < DISK_SCAN_LINK_LIMIT:
            self.links.add(info.st_ino)
        else:
            self.links_truncated = True
        return False

    def add_file(self, path: Path, info: os.stat_result) -> None:
        """Count one file for the directories above it, up to the depth."""
        if self.seen(info):
            return
        sizes = info.st_blocks * BLOCK_BYTES, info.st_size
        row = (*sizes, str(path))
        if len(self.largest) < self.top:
            heapq.heappush(self.largest, row)
        else:
            heapq.heappushpop(self.largest, row)
        parts = path.parent.relative_to(self.root).parts[:self.depth]
        for level in range(len(parts) + 1):
            total = self.totals.setdefault(
                str(self.root.joinpath(*parts[:level])), [0, 0])
            total[0] += sizes[0]
            total[1] += sizes[1]


def _filesystem_capacity(path: Path) -> dict[str, Any]:
    """Return byte and percentage capacity for the filesystem containing ``path``."""
    data = os.statvfs(path)
    total = data.f_blocks * data.f_frsize
    free = data.f_bavail * data.f_frsize
    used = max(0, total - free)
    return {'total': total, 'used': used, 'free': free,
            'percent': round((used * 100 / total) if total else 0, 2)}


def _list_directory(scan: DiskScan, directory: Path) -> Iterator[os.DirEntry]:
    """Yield the entries of one directory, also if reading stops halfway."""
    try:
        with os.scandir(directory) as entries:
            yield from entries
    except OSError as exc:
        # Without the first directory there is no result at all.
        if directory == scan.root:
            raise RuntimeError(
                f'The directory cannot be read: {exc.strerror}') from exc
        scan.skip(str(directory), exc)


def _scan_tree(root: Path, depth: int, top: int, job: str | None) -> DiskScan:
    """Scan one filesystem without following symlinks or crossing mount devices."""
    device = root.stat().st_dev
    scan = DiskScan(root, depth, top)
    stack = [root]
    while stack:
        perf_state._raise_if_cancelled(job)
        for entry in _list_directory(scan, stack.pop()):
            scan.entries += 1
            if scan.entries > DISK_SCAN_ENTRY_LIMIT:
                scan.truncated = True
                return scan
            if scan.entries % 256 == 0:
                perf_state._raise_if_cancelled(job)
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                scan.skip(entry.path, exc)
                continue
            if info.st_dev != device:
                continue
            if stat.S_ISDIR(info.st_mode):
                stack.append(Path(entry.path))
            elif stat.S_ISREG(info.st_mode):
                scan.add_file(Path(entry.path), info)
    return scan


def _disk_findings(capacity: dict[str, Any]) -> list[dict[str, Any]]:
    """Report filesystem pressure without inspecting retained product state."""
    percent = float(capacity.get('percent') or 0)
    if percent < 85:
        return []
    return [{'severity': 'critical' if percent >= 95 else 'warning',
             'message': f'Filesystem is {percent:.1f}% full'}]


def do_disk_usage(path: str, depth: int, top: int, job: str | None = None) -> dict[str, Any]:
    """Analyze capacity and largest files/directories on one filesystem.

    "allocated" is the space on the disk and "bytes" the length of the files.
    A file with several names counts once, in the directory where the scan
    finds it first. Blocks that copies or snapshots share are counted for each
    file, so the result does not tell how much space a deletion would free.
    """
    root = validate_disk_scan(path, depth, top)
    started = time.monotonic()
    capacity = _filesystem_capacity(root)
    scan = _scan_tree(root, depth, top, job)
    directories = [
        (*sizes, name) for name, sizes in scan.totals.items() if name != str(root)]
    rows = {name: [{'path': row[2], 'allocated': row[0], 'bytes': row[1]}
                   for row in sorted(found, reverse=True)[:top]]
            for name, found in (('directories', directories), ('files', scan.largest))}
    return {
        'ok': True, 'node': socket.gethostname().split('.')[0], 'path': str(root),
        'depth': depth, 'top': top, 'filesystem': capacity, **rows,
        'findings': _disk_findings(capacity), 'entries': scan.entries,
        'truncated': scan.truncated, 'links_truncated': scan.links_truncated,
        'skipped': scan.skipped, 'skipped_paths': scan.skipped_paths,
        'elapsed': round(time.monotonic() - started, 3),
    }
