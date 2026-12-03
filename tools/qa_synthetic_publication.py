"""Exercise fixed create-only evidence publication in a private local directory."""
from __future__ import annotations

import hashlib
import os
import stat
import tempfile

PAYLOAD = b'{"fixture":"fixed-local-report","live_pass":false}'
PIN = hashlib.sha256(PAYLOAD).hexdigest()
TARGET = 'fixture-report.json'
STAGING = '.fixture-staging'
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _report(state: str) -> dict:
    """Expose only local diagnostic status, never native authority."""
    return dict(schema='pve-toolkit/qa-synthetic-publication/1', state=state,
                native_verified=False, durability_verified=False,
                publication_allowed=False, execution_allowed=False,
                replay_allowed=False, resource_release_allowed=False)


def _identity(info: os.stat_result) -> tuple:
    """Compare regular file incarnation and observed metadata."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _readback(directory: int) -> bool:
    """Read fixed bounded bytes and corroborate leaf identity without links."""
    named_before = os.stat(TARGET, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(named_before.st_mode):
        return False
    fd = os.open(TARGET, FLAGS, dir_fd=directory)
    try:
        before = os.fstat(fd)
        if (_identity(named_before) != _identity(before)
                or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_size != len(PAYLOAD)):
            return False
        with os.fdopen(os.dup(fd), 'rb') as stream:
            raw = stream.read(len(PAYLOAD) + 1)
        after = os.fstat(fd)
        named = os.stat(TARGET, dir_fd=directory, follow_symlinks=False)
        return (_identity(before) == _identity(after) == _identity(named)
                and raw == PAYLOAD and hashlib.sha256(raw).hexdigest() == PIN)
    finally:
        os.close(fd)


def _existing(directory: int) -> str:
    """Classify existing evidence without changing its bytes or retrying."""
    try:
        return 'exists-held' if _readback(directory) else 'conflict-held'
    except OSError:
        return 'unknown-held'


def _stage(fd: int) -> None:
    """Write the fixed report and sync file data before exposing its name."""
    with os.fdopen(os.dup(fd), 'wb') as stream:
        stream.write(PAYLOAD)
        stream.flush()
        os.fsync(stream.fileno())
    if os.fstat(fd).st_size != len(PAYLOAD):
        raise OSError('incomplete fixture')


def _create(directory: int) -> str:
    """Link a complete staging inode exclusively; never replace the target."""
    fd = os.open(STAGING, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=directory)
    try:
        _stage(fd)
        try:
            os.link(STAGING, TARGET, src_dir_fd=directory,
                    dst_dir_fd=directory, follow_symlinks=False)
        except FileExistsError:
            return 'exists-race-held'
    finally:
        try:
            os.unlink(STAGING, dir_fd=directory)
        finally:
            os.close(fd)
    os.fsync(directory)
    return 'created-readback-held' if _readback(directory) else 'conflict-held'


def _exercise(directory: int) -> dict:
    """Run one fixed local attempt; any uncertain write outcome stays held."""
    try:
        info = os.fstat(directory)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            return _report('scope-invalid-held')
        try:
            os.stat(TARGET, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return _report(_create(directory))
        return _report(_existing(directory))
    except OSError:
        return _report('unknown-held')


def exercise() -> dict:
    """Exercise only a fresh temporary scope, not a retained job directory."""
    with tempfile.TemporaryDirectory(prefix='pve-qa-fixed-publication-') as path:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            return _exercise(fd)
        finally:
            os.close(fd)
